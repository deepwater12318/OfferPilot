"""面试知识库业务服务、Top 200 批量初始化、错题本管理与流式 RAG 问答核心模块。

主要功能：
1. 知识点 CRUD 与多维筛选排序（按赛道、分类、来源桶、星级区间、掌握度与关键字检索）；
2. ``sync_item_chunks_and_index`` / ``seed_starter_knowledge``：
   - 对单条或 Top 200 全量知识点执行父子切分与向量化，其中批量种子导入调用 ``bulk_upsert_items`` 一次性写入 SQLite FTS5 与 LanceDB；
3. ``expand_knowledge_item``：调用大模型（或离线结构化模板）补充源码参数实践与连环追问；
4. 错题本（``WrongQuestion``）的增删改查；
5. ``stream_rag_chat_sse``：两阶段混合检索（RRF + ``asyncio.to_thread`` Cross-Encoder 精排）后**先发送 ``citations`` 事件**给前端渲染参考卡片，再流式输出 LLM 答案；若未配置 AI 服务、无命中切片或流式请求失败，自动平滑降级为基于命中原文的离线确定性标准答案（``used_fallback=True``）。
"""

from collections.abc import AsyncIterator
import asyncio
import json
import logging
from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.ai_service import AIServiceError, build_ai_service
from app.core.models import KnowledgeChunk, KnowledgeItem, WrongQuestion
from app.interview.chunker import chunk_markdown_parent_child, compute_knowledge_star
from app.interview.embeddings import EmbeddingService
from app.interview.schemas import (
    BatchDeleteKnowledgeResult,
    KnowledgeCategoryCount,
    KnowledgeChunkOut,
    KnowledgeItemCreate,
    KnowledgeItemDetailOut,
    KnowledgeItemOut,
    KnowledgeItemUpdate,
    KnowledgeListOut,
    KnowledgeSourceCount,
    RagChatRequest,
    RagChunkHit,
    SeedStarterResult,
    WrongQuestionCreate,
    WrongQuestionOut,
    WrongQuestionUpdate,
)
from app.interview.seed_data import STARTER_KNOWLEDGE_ITEMS
from app.interview.vector_store import HybridIndexManager

logger = logging.getLogger(__name__)


def _display_star(item: KnowledgeItem) -> float:
    """计算最终展示星级：优先取人工覆写星级，否则取公式计算星级，并钳位到 ``[1.0, 5.0]``。"""
    val = item.manual_star_override if item.manual_star_override is not None else item.computed_star
    return round(max(1.0, min(5.0, float(val))), 1)


def to_knowledge_out(
    db: Session,
    item: KnowledgeItem,
    *,
    chunk_count_override: int | None = None,
) -> KnowledgeItemOut:
    """将 ``KnowledgeItem`` ORM 对象转换为列表响应模型，支持传入批量聚合的切片数以避免 N+1 查询。"""
    chunk_count = (
        chunk_count_override
        if chunk_count_override is not None
        else db.query(KnowledgeChunk.id)
        .filter(KnowledgeChunk.knowledge_item_id == item.id)
        .count()
    )
    return KnowledgeItemOut(
        id=item.id,
        title=item.title,
        track=item.track,
        category=item.category,
        source_type=item.source_type,
        source_ref=item.source_ref,
        company_tag=item.company_tag,
        summary=item.summary,
        base_weight=item.base_weight,
        recent_freq=item.recent_freq,
        computed_star=item.computed_star,
        manual_star_override=item.manual_star_override,
        display_star=_display_star(item),
        mastery=item.mastery,
        review_count=item.review_count,
        chunk_count=chunk_count,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def to_knowledge_detail_out(db: Session, item: KnowledgeItem) -> KnowledgeItemDetailOut:
    """组装包含完整 Markdown 正文与有序父子切片详情的知识点响应对象。"""
    chunks = (
        db.query(KnowledgeChunk)
        .filter(KnowledgeChunk.knowledge_item_id == item.id)
        .order_by(KnowledgeChunk.chunk_index.asc(), KnowledgeChunk.id.asc())
        .all()
    )
    base = to_knowledge_out(db, item)
    return KnowledgeItemDetailOut(
        **base.model_dump(),
        content_md=item.content_md,
        chunks=[
            KnowledgeChunkOut(
                id=c.id,
                knowledge_item_id=c.knowledge_item_id,
                chunk_index=c.chunk_index,
                heading_path=c.heading_path,
                child_text=c.child_text,
                parent_text=c.parent_text,
            )
            for c in chunks
        ],
    )


async def sync_item_chunks_and_index(
    db: Session,
    item: KnowledgeItem,
    index_manager: HybridIndexManager,
    embedder: EmbeddingService,
) -> int:
    """对单条知识点重新执行父子切分，并同步更新 SQLite 切片表、FTS5 与 LanceDB 索引。"""
    db.query(KnowledgeChunk).filter(KnowledgeChunk.knowledge_item_id == item.id).delete(
        synchronize_session=False
    )
    db.commit()

    pieces = chunk_markdown_parent_child(item.title, item.content_md)
    chunk_rows: list[KnowledgeChunk] = []
    texts_to_embed: list[str] = []
    for idx, piece in enumerate(pieces):
        row = KnowledgeChunk(
            knowledge_item_id=item.id,
            chunk_index=idx,
            heading_path=piece["heading_path"],
            child_text=piece["child_text"],
            parent_text=piece["parent_text"],
            track=item.track,
            category=item.category,
        )
        db.add(row)
        chunk_rows.append(row)
        # 向量化文本拼接「标题 + 面包屑路径 + 子块正文」，提高短子块的主题辨识度
        texts_to_embed.append(f"{item.title} {piece['heading_path']} {piece['child_text']}")

    db.commit()
    for row in chunk_rows:
        db.refresh(row)

    if chunk_rows:
        vectors = await embedder.embed_texts(texts_to_embed)
        index_manager.upsert_item_chunks(db, item, chunk_rows, vectors)
    else:
        index_manager.delete_item_chunks(db, item.id)
    return len(chunk_rows)


def _source_bucket(item: KnowledgeItem) -> str:
    """将知识点归类为前端左侧边栏展示的来源聚合标签（精选 Top 200 / 开源仓库 / 本地导入）。"""
    if item.source_type == "curated":
        return "精选 Top 200"
    tag = (item.company_tag or "").strip()
    if tag:
        return tag.split(" · ")[0].strip()[:40] or "开源导入"
    return "本地/面经导入"


def list_knowledge_items(
    db: Session,
    *,
    track: str | None = None,
    category: str | None = None,
    source_tag: str | None = None,
    min_star: float | None = None,
    max_star: float | None = None,
    mastery: str | None = None,
    only_unmastered: bool = False,
    q: str | None = None,
    sort: str = "star",
) -> KnowledgeListOut:
    """按赛道、分类、来源、星级区间、掌握度与关键字查询知识点，并聚合统计各维度计数。"""
    base_query = db.query(KnowledgeItem)
    if track and track != "all":
        base_query = base_query.filter(KnowledgeItem.track == track)
    all_in_track = base_query.all()

    cat_map: dict[tuple[str, str], int] = {}
    src_map: dict[str, int] = {}
    high_star_count = 0
    mid_star_count = 0
    unmastered_count = 0
    for it in all_in_track:
        d_star = _display_star(it)
        if d_star >= 4.6:
            high_star_count += 1
        elif d_star >= 3.8:
            mid_star_count += 1
        if it.mastery in ("unmastered", "fuzzy"):
            unmastered_count += 1
        key = (it.category, it.track)
        cat_map[key] = cat_map.get(key, 0) + 1
        sb = _source_bucket(it)
        src_map[sb] = src_map.get(sb, 0) + 1

    categories = [
        KnowledgeCategoryCount(category=cat, track=tr, count=cnt)
        for (cat, tr), cnt in sorted(cat_map.items(), key=lambda x: (-x[1], x[0][0]))
    ]
    sources = [
        KnowledgeSourceCount(source=src, count=cnt)
        for src, cnt in sorted(src_map.items(), key=lambda x: (-x[1], x[0]))
    ]

    q_lower = (q or "").strip().lower()
    filtered: list[KnowledgeItem] = []
    for it in all_in_track:
        if category and category != "all" and it.category != category:
            continue
        if source_tag and source_tag != "all":
            if source_tag == "curated":
                if it.source_type != "curated":
                    continue
            elif _source_bucket(it) != source_tag:
                continue
        d_star = _display_star(it)
        if min_star is not None and d_star < min_star:
            continue
        if max_star is not None and d_star > max_star:
            continue
        if only_unmastered and it.mastery not in ("unmastered", "fuzzy"):
            continue
        if mastery and mastery != "all" and it.mastery != mastery:
            continue
        if q_lower:
            haystack = f"{it.title}\n{it.category}\n{it.company_tag}\n{it.summary}\n{it.content_md}".lower()
            if q_lower not in haystack:
                continue
        filtered.append(it)

    if sort == "freq":
        filtered.sort(key=lambda x: (-x.recent_freq, -_display_star(x), -x.id))
    elif sort == "star":
        filtered.sort(key=lambda x: (-_display_star(x), -x.recent_freq, -x.id))
    elif sort == "recent":
        filtered.sort(key=lambda x: -x.id)
    else:
        # Priority: unmastered/fuzzy first, then highest effective star & recent frequency.
        mastery_rank = {"unmastered": 2, "fuzzy": 1, "mastered": 0}
        filtered.sort(
            key=lambda x: (
                -mastery_rank.get(x.mastery, 1),
                -_display_star(x),
                -x.recent_freq,
                -x.id,
            )
        )

    # 批量 GROUP BY 统计各知识点的切片数，避免列表渲染触发 N+1 查询
    wrong_cnt = db.query(WrongQuestion).filter(WrongQuestion.resolved.is_(False)).count()
    filtered_ids = [it.id for it in filtered]
    chunk_counts_map: dict[int, int] = {}
    if filtered_ids:
        rows = (
            db.query(KnowledgeChunk.knowledge_item_id, func.count(KnowledgeChunk.id))
            .filter(KnowledgeChunk.knowledge_item_id.in_(filtered_ids))
            .group_by(KnowledgeChunk.knowledge_item_id)
            .all()
        )
        chunk_counts_map = {int(kid): int(cnt) for kid, cnt in rows}

    return KnowledgeListOut(
        items=[
            to_knowledge_out(db, it, chunk_count_override=chunk_counts_map.get(it.id, 0))
            for it in filtered
        ],
        total=len(filtered),
        categories=categories,
        sources=sources,
        high_star_count=high_star_count,
        mid_star_count=mid_star_count,
        unmastered_count=unmastered_count,
        wrong_question_count=wrong_cnt,
    )


def get_knowledge_detail(db: Session, item_id: int) -> KnowledgeItemDetailOut:
    """获取单条知识点的完整正文与切片详情，不存在时返回 404。"""
    item = db.get(KnowledgeItem, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="知识点不存在")
    return to_knowledge_detail_out(db, item)


async def create_knowledge_item(
    db: Session,
    index_manager: HybridIndexManager,
    embedder: EmbeddingService,
    payload: KnowledgeItemCreate,
) -> KnowledgeItemDetailOut:
    """新建知识点，计算初始对数星级并即时完成父子切片与双路索引写入。"""
    computed = compute_knowledge_star(payload.base_weight, payload.recent_freq)
    summary = payload.summary.strip() or payload.content_md.strip().splitlines()[0][:140]
    item = KnowledgeItem(
        title=payload.title.strip(),
        track=payload.track,
        category=payload.category.strip(),
        source_type=payload.source_type,
        source_ref=payload.source_ref.strip(),
        company_tag=payload.company_tag.strip(),
        summary=summary,
        content_md=payload.content_md.strip(),
        base_weight=payload.base_weight,
        recent_freq=payload.recent_freq,
        computed_star=computed,
        manual_star_override=payload.manual_star_override,
        mastery=payload.mastery,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    await sync_item_chunks_and_index(db, item, index_manager, embedder)
    return to_knowledge_detail_out(db, item)


async def update_knowledge_item(
    db: Session,
    index_manager: HybridIndexManager,
    embedder: EmbeddingService,
    item_id: int,
    payload: KnowledgeItemUpdate,
) -> KnowledgeItemDetailOut:
    """局部更新知识点；仅当标题、分类或正文变更时才触发重切片与索引重建。"""
    item = db.get(KnowledgeItem, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="知识点不存在")

    needs_reindex = False
    if payload.title is not None:
        item.title = payload.title.strip()
        needs_reindex = True
    if payload.category is not None:
        item.category = payload.category.strip()
        needs_reindex = True
    if payload.company_tag is not None:
        item.company_tag = payload.company_tag.strip()
    if payload.summary is not None:
        item.summary = payload.summary.strip()
    if payload.content_md is not None:
        item.content_md = payload.content_md.strip()
        needs_reindex = True
    if payload.mastery is not None:
        item.mastery = payload.mastery
    if payload.clear_manual_star:
        item.manual_star_override = None
    elif payload.manual_star_override is not None:
        item.manual_star_override = payload.manual_star_override
    if payload.increment_review:
        item.review_count = int(item.review_count or 0) + 1

    db.commit()
    db.refresh(item)
    if needs_reindex:
        await sync_item_chunks_and_index(db, item, index_manager, embedder)
    return to_knowledge_detail_out(db, item)


def delete_knowledge_item(
    db: Session,
    index_manager: HybridIndexManager,
    item_id: int,
) -> None:
    """删除单条知识点，并同步清理其 FTS5、内存镜像与 LanceDB 索引切片。"""
    item = db.get(KnowledgeItem, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="知识点不存在")
    index_manager.delete_item_chunks(db, item.id)
    db.delete(item)
    db.commit()


def batch_delete_knowledge_items(
    db: Session,
    index_manager: HybridIndexManager,
    ids: list[int],
) -> BatchDeleteKnowledgeResult:
    """批量删除指定 ID 的知识点并一次性清理双路检索索引。"""
    unique_ids = sorted({int(i) for i in ids if i is not None})
    if not unique_ids:
        return BatchDeleteKnowledgeResult(deleted_count=0)
    rows = db.query(KnowledgeItem).filter(KnowledgeItem.id.in_(unique_ids)).all()
    if not rows:
        return BatchDeleteKnowledgeResult(deleted_count=0)
    found_ids = [r.id for r in rows]
    index_manager.delete_items_chunks(db, found_ids)
    for row in rows:
        db.delete(row)
    db.commit()
    return BatchDeleteKnowledgeResult(deleted_count=len(found_ids))


async def seed_starter_knowledge(
    db: Session,
    index_manager: HybridIndexManager,
    embedder: EmbeddingService,
    *,
    refresh_existing: bool = False,
) -> SeedStarterResult:
    """批量导入精选 Top 200 Java/AI 种子题库；支持通过 ``refresh_existing`` 刷新已有题干与星级。

    全流程采用批量化处理：先汇总待处理条目并一次性落库生成主键，再集中执行父子切片、
    单次批量向量化（``embed_texts``），最后通过 ``index_manager.bulk_upsert_items``
    统一写入 SQLite FTS5 与 LanceDB，大幅缩短冷启动与一键导入耗时。
    """
    existing_by_ref = {
        row.source_ref: row
        for row in db.query(KnowledgeItem).filter(KnowledgeItem.source_ref != "").all()
    }

    target_items: list[KnowledgeItem] = []
    created_count = 0
    for spec in STARTER_KNOWLEDGE_ITEMS:
        existing = existing_by_ref.get(spec["source_ref"])
        computed = compute_knowledge_star(spec["base_weight"], spec["recent_freq"])
        if existing is not None:
            if not refresh_existing:
                continue
            existing.title = spec["title"]
            existing.track = spec["track"]
            existing.category = spec["category"]
            existing.company_tag = spec["company_tag"]
            existing.summary = spec["summary"]
            existing.content_md = spec["content_md"]
            existing.base_weight = spec["base_weight"]
            existing.recent_freq = spec["recent_freq"]
            existing.computed_star = computed
            target_items.append(existing)
            continue

        item = KnowledgeItem(
            title=spec["title"],
            track=spec["track"],
            category=spec["category"],
            source_type="curated",
            source_ref=spec["source_ref"],
            company_tag=spec["company_tag"],
            summary=spec["summary"],
            content_md=spec["content_md"],
            base_weight=spec["base_weight"],
            recent_freq=spec["recent_freq"],
            computed_star=computed,
            mastery="unmastered",
        )
        db.add(item)
        target_items.append(item)
        created_count += 1

    total_chunks = 0
    if target_items:
        db.commit()
        for item in target_items:
            db.refresh(item)

        target_ids = [it.id for it in target_items]
        db.query(KnowledgeChunk).filter(KnowledgeChunk.knowledge_item_id.in_(target_ids)).delete(
            synchronize_session=False
        )
        db.commit()

        per_item_chunks: list[tuple[KnowledgeItem, list[KnowledgeChunk], list[str]]] = []
        all_texts: list[str] = []
        for item in target_items:
            pieces = chunk_markdown_parent_child(item.title, item.content_md)
            rows: list[KnowledgeChunk] = []
            texts: list[str] = []
            for idx, piece in enumerate(pieces):
                row = KnowledgeChunk(
                    knowledge_item_id=item.id,
                    chunk_index=idx,
                    heading_path=piece["heading_path"],
                    child_text=piece["child_text"],
                    parent_text=piece["parent_text"],
                    track=item.track,
                    category=item.category,
                )
                db.add(row)
                rows.append(row)
                texts.append(f"{item.title} {piece['heading_path']} {piece['child_text']}")
            per_item_chunks.append((item, rows, texts))
            all_texts.extend(texts)

        db.commit()
        for _, rows, _ in per_item_chunks:
            for row in rows:
                db.refresh(row)

        all_vectors = await embedder.embed_texts(all_texts) if all_texts else []
        entries: list[tuple[KnowledgeItem, list[KnowledgeChunk], list[list[float]]]] = []
        offset = 0
        for item, rows, texts in per_item_chunks:
            cnt = len(texts)
            entries.append((item, rows, all_vectors[offset : offset + cnt]))
            offset += cnt
            total_chunks += cnt

        # 一次性批量更新 FTS5 与 LanceDB 索引，避免 200 次独立建表/提交开销
        index_manager.bulk_upsert_items(db, entries)

    total_count = db.query(KnowledgeItem).count()
    if total_chunks == 0:
        total_chunks = db.query(KnowledgeChunk).count()
    return SeedStarterResult(
        created_count=created_count,
        total_count=total_count,
        chunk_count=total_chunks,
    )


async def expand_knowledge_item(
    db: Session,
    ai_service,
    index_manager: HybridIndexManager,
    embedder: EmbeddingService,
    item_id: int,
) -> KnowledgeItemDetailOut:
    """为指定知识点补充深度源码解析与连环追问（AI 不可用时降级为离线结构化扩展），并重建索引。"""
    item = db.get(KnowledgeItem, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="知识点不存在")

    extra_md = ""
    if is_ai_service_ready(ai_service):
        prompt = (
            f"请针对面试知识点《{item.title}》（分类：{item.category}），在已有笔记基础上补充深度内容。\n"
            "严格使用以下两个 Markdown 小节输出（中文，直接给干货，约 400 字，包含关键代码或调优参数与 2 个大厂连环追问Q&A）：\n"
            "## 深度源码与生产参数实践\n...\n\n## 连环追问与踩坑核对清单\n...\n\n"
            f"已有内容参考：\n{item.content_md[:1800]}"
        )
        try:
            extra_md = (
                await ai_service.chat_completion(
                    [{"role": "user", "content": prompt}],
                    tier="primary",
                    temperature=0.3,
                )
            ).strip()
        except AIServiceError as exc:
            logger.warning("AI expand failed, falling back to structured expansion checklist: %s", exc)

    if not extra_md:
        extra_md = (
            "## 面试答题深挖清单（离线结构化扩展）\n"
            f"- **边界与异常场景**：在回答《{item.title}》时，主动说明高并发、节点宕机、超时重试或内存触顶时的兜底动作。\n"
            "- **监控指标与排障指令**：结合压测数据、线上告警阈值及排查工具（如 Arthas / `EXPLAIN` / `ss -ant` / Langfuse Trace）形成工程闭环。"
        )

    if "## 深度源码与生产参数实践" not in item.content_md and "## 面试答题深挖清单" not in item.content_md:
        item.content_md = f"{item.content_md.rstrip()}\n\n{extra_md}"
        db.commit()
        db.refresh(item)
        await sync_item_chunks_and_index(db, item, index_manager, embedder)

    return to_knowledge_detail_out(db, item)


def _to_wrong_out(row: WrongQuestion) -> WrongQuestionOut:
    """将 ``WrongQuestion`` ORM 记录转换为错题本响应模型。"""
    return WrongQuestionOut(
        id=row.id,
        knowledge_item_id=row.knowledge_item_id,
        session_id=row.session_id,
        title=row.title,
        track=row.track,
        category=row.category,
        question_text=row.question_text,
        user_answer=row.user_answer,
        ideal_answer=row.ideal_answer,
        weakness_note=row.weakness_note,
        score=row.score,
        review_count=row.review_count,
        resolved=bool(row.resolved),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def list_wrong_questions(
    db: Session,
    *,
    resolved: bool | None = None,
    track: str | None = None,
) -> list[WrongQuestionOut]:
    """查询错题本列表（默认未解决优先，按 ID 倒序排列）。"""
    query = db.query(WrongQuestion)
    if resolved is not None:
        query = query.filter(WrongQuestion.resolved.is_(resolved))
    if track and track != "all":
        query = query.filter(WrongQuestion.track == track)
    rows = query.order_by(WrongQuestion.resolved.asc(), WrongQuestion.id.desc()).all()
    return [_to_wrong_out(r) for r in rows]


def create_wrong_question(db: Session, payload: WrongQuestionCreate) -> WrongQuestionOut:
    """手动新增一条错题记录并入库。"""
    title = payload.title.strip() or payload.question_text.strip()[:80]
    row = WrongQuestion(
        knowledge_item_id=payload.knowledge_item_id,
        session_id=payload.session_id,
        title=title,
        track=payload.track,
        category=payload.category.strip(),
        question_text=payload.question_text.strip(),
        user_answer=payload.user_answer.strip(),
        ideal_answer=payload.ideal_answer.strip(),
        weakness_note=payload.weakness_note.strip(),
        score=payload.score,
        review_count=0,
        resolved=False,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _to_wrong_out(row)


def update_wrong_question(db: Session, wrong_id: int, payload: WrongQuestionUpdate) -> WrongQuestionOut:
    """更新错题解决状态、薄弱点笔记、参考答案或累计复习次数。"""
    row = db.get(WrongQuestion, wrong_id)
    if row is None:
        raise HTTPException(status_code=404, detail="错题记录不存在")
    if payload.resolved is not None:
        row.resolved = payload.resolved
    if payload.weakness_note is not None:
        row.weakness_note = payload.weakness_note.strip()
    if payload.ideal_answer is not None:
        row.ideal_answer = payload.ideal_answer.strip()
    if payload.increment_review:
        row.review_count = int(row.review_count or 0) + 1
    db.commit()
    db.refresh(row)
    return _to_wrong_out(row)


def delete_wrong_question(db: Session, wrong_id: int) -> None:
    """从错题本中删除指定错题记录。"""
    row = db.get(WrongQuestion, wrong_id)
    if row is None:
        raise HTTPException(status_code=404, detail="错题记录不存在")
    db.delete(row)
    db.commit()


def _format_sse(payload: dict) -> str:
    """将字典序列化为标准 Server-Sent Events（SSE）``data: ...\\n\\n`` 帧。"""
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _deterministic_rag_answer(db: Session, query: str, hits: list[RagChunkHit]) -> str:
    """离线确定性降级回答生成器：在未配置 LLM 或模型调用异常时，直接从最高命中知识点返回完整标准笔记。"""
    if not hits:
        return (
            f"本地星级知识库暂未检索到与「{query}」直接匹配的考点。\n\n"
            "可尝试换个技术关键词，或点击顶部「一键导入 Top 200 高频题库」扩充题库后再试。"
        )

    top_hit = hits[0]
    top_item = db.get(KnowledgeItem, top_hit.knowledge_item_id)
    if top_item is not None and top_item.content_md.strip():
        return (
            f"### {top_item.title} [1]\n\n"
            f"{top_item.content_md.strip()}"
        )

    # 兜底分支：若父知识点在并发下已被删除，则按顺序合并去重命中切片的父上下文块
    seen_texts: set[str] = set()
    sections: list[str] = [f"### {top_hit.title} [1]"]
    for idx, hit in enumerate(hits, start=1):
        if hit.knowledge_item_id != top_hit.knowledge_item_id:
            continue
        block = hit.parent_text.strip()
        if block and block not in seen_texts:
            seen_texts.add(block)
            sections.append(f"{block} [{idx}]")
    return "\n\n".join(sections)


def is_ai_service_ready(ai_service) -> bool:
    """检查 AI 客户端是否具备可用凭据（无配置对象的 Mock 测试实例默认放行；本地 localhost 允许无 Key）。"""
    if ai_service is None:
        return False
    ai_cfg = getattr(ai_service, "config", None)
    if ai_cfg is None:
        return True
    base_url = (getattr(ai_cfg, "base_url", None) or "").strip().lower()
    if not base_url:
        return False
    api_key = (getattr(ai_cfg, "api_key", None) or "").strip()
    if not api_key and not any(host in base_url for host in ("localhost", "127.0.0.1")):
        return False
    return True


async def stream_rag_chat_sse(
    db: Session,
    ai_service,
    index_manager: HybridIndexManager,
    embedder: EmbeddingService,
    payload: RagChatRequest,
    *,
    reranker=None,
) -> AsyncIterator[str]:
    """执行两阶段混合检索并流式输出带 ``[1]/[2]`` 角标引用的 RAG 面试问答 SSE 事件流。

    核心流程：
    1. 阶段一召回：计算查询向量并调用 ``hybrid_search``（LanceDB + FTS5 + RRF），若启用精排则扩大粗召回窗口；
    2. 阶段二精排：通过 ``asyncio.to_thread`` 在线程池运行 Cross-Encoder 精排，避免阻塞异步事件循环；
    3. 先发引用：优先推送 ``type="citations"`` 事件让前端立即渲染命中出处卡片；
    4. 生成与降级：若 AI 未就绪或未命中，直接推送 ``_deterministic_rag_answer`` 离线回答并标记 ``used_fallback=True``；否则流式转发 LLM 增量，异常或空响应时亦自动降级兜底。
    """
    query_vec = await embedder.embed_query(payload.query)
    cand_k = max(15, payload.top_k * 3) if reranker is not None else payload.top_k
    hits = index_manager.hybrid_search(
        db,
        payload.query,
        query_vec,
        track=payload.track,
        top_k=cand_k,
    )
    if reranker is not None and hits:
        # Cross-Encoder 推理为 CPU 密集同步操作，放入工作线程防止卡死事件循环
        hits = await asyncio.to_thread(reranker.rerank_hits_sync, payload.query, hits, top_k=payload.top_k)

    # 先发 citations 事件，保证无论后续是否触发离线降级，前端都能展示可溯源引用卡片
    citations_payload = [h.model_dump() for h in hits]
    yield _format_sse({"type": "citations", "citations": citations_payload})

    # 离线或无命中分支：触发确定性标准答案降级，不报错中断对话
    if not is_ai_service_ready(ai_service) or not hits:
        fallback_text = _deterministic_rag_answer(db, payload.query, hits)
        yield _format_sse({"type": "delta", "content": fallback_text})
        yield _format_sse(
            {"type": "done", "clean_reply": fallback_text, "citations": citations_payload, "used_fallback": True}
        )
        return

    context_blocks: list[str] = []
    for idx, hit in enumerate(hits, start=1):
        context_blocks.append(
            f"[{idx}] 标题：《{hit.title}》 | 章节：{hit.heading_path} | 星级：{hit.display_star}\n"
            f"核心切片：{hit.child_text}\n"
            f"完整上下文：{hit.parent_text[:1200]}"
        )

    system_prompt = (
        "你是 OfferPilot 资深技术面试私教。请严格依据下方检索到的标准知识库内容，直接输出清晰、准确、可直接背诵作答的标准答案。\n"
        "输出规范：\n"
        "1. 禁止堆砌寒暄或重复原文片段编号，用简洁规范的 Markdown 组织：**先给一句话核心结论 -> 分点讲底层原理/流程 -> 关键参数或代码 -> 面试追问避坑**；\n"
        "2. 仅在核心结论末尾用极简角标 `[1]`、`[2]` 标明引用出处编号（对应上下文中的 `[1]`..`[N]`），切勿输出 `[ref:...]` 等长标签；\n"
        "3. 如果检索内容不足以回答问题，明确指出缺失部分，严禁无依据胡编。"
    )

    messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
    for msg in payload.history[-6:]:
        role = msg.get("role")
        content = (msg.get("content") or "").strip()
        if role in ("user", "assistant") and content:
            messages.append({"role": role, "content": content[:1200]})
    messages.append(
        {
            "role": "user",
            "content": (
                f"【检索到的本地知识库参考资料】\n"
                + "\n---\n".join(context_blocks)
                + f"\n\n【用户提问】\n{payload.query}"
            ),
        }
    )

    accumulated = ""
    try:
        async for delta in ai_service.stream_chat_completion(messages, tier="primary", temperature=0.2):
            accumulated += delta
            yield _format_sse({"type": "delta", "content": delta})

        if not accumulated.strip():
            accumulated = _deterministic_rag_answer(db, payload.query, hits)
            yield _format_sse({"type": "delta", "content": accumulated})

        yield _format_sse(
            {
                "type": "done",
                "clean_reply": accumulated.strip(),
                "citations": citations_payload,
                "used_fallback": False,
            }
        )
    except AIServiceError as exc:
        logger.warning("RAG LLM stream failed, returning direct clean standard answer: %s", exc)
        fallback_text = _deterministic_rag_answer(db, payload.query, hits)
        combined = (
            f"{accumulated.strip()}\n\n---\n{fallback_text}"
            if accumulated.strip()
            else fallback_text
        )
        yield _format_sse(
            {"type": "delta", "content": fallback_text if not accumulated.strip() else f"\n\n---\n{fallback_text}"}
        )
        yield _format_sse(
            {
                "type": "done",
                "clean_reply": combined,
                "citations": citations_payload,
                "used_fallback": True,
            }
        )
