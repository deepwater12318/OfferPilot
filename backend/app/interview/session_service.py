"""模拟面试五阶段状态机、多维评分、RAG 抽题追问与错题自动沉淀服务模块。

核心机制：
1. **五阶段面试状态机（``STAGES``）**：
   ``intro``（自我介绍摸底） -> ``resume_deep_dive``（简历项目深挖） -> ``fundamentals``（高频八股 & JD 考察） -> ``system_design``（高并发/AI 场景设计） -> ``wrap_up``（总结复盘）。
   - 混合模式（``mixed``）按每阶段作答次数自动推进（intro 1 轮，其余各 2 轮），也可由候选人显式触发 ``next_stage``；
   - 专项模式（如 ``fundamentals``）默认连续考察 4 轮后转入 ``wrap_up``。
2. **双模评估与离线确定性降级**：
   - 每次作答先运行 ``_deterministic_evaluate_answer`` 生成基线分数与参考话术，若 AI 服务就绪则进一步用快速档位 LLM 输出结构化 JSON 评分，失败时无感回退；
   - 开场白、思路提示（``hint``）、追问及最终复盘报告均内置确定性模板兜底。
3. **五维滚动评分与错题自动沉淀**：
   - 实时计算 ``project_depth / fundamentals / system_design / ai_engineering / communication`` 五维滚动均分；
   - 得分 ``< 70`` 自动写入错题本 ``WrongQuestion`` 并下调关联知识点掌握度（``< 55`` 标为 ``unmastered``，否则 ``fuzzy``）；若原为未掌握且得分 ``>= 82``，则自动晋升为 ``fuzzy``。
"""

from collections.abc import AsyncIterator
from datetime import datetime, timezone
import json
import logging
import re
import uuid
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.ai_service import AIServiceError
from app.core.models import (
    JobPosting,
    KnowledgeItem,
    MockInterviewSession,
    ResumeVersion,
    WrongQuestion,
)
from app.interview.embeddings import EmbeddingService
from app.interview.knowledge_service import _to_wrong_out, is_ai_service_ready as _ai_available
from app.interview.schemas import (
    InterviewScores,
    InterviewTurn,
    MockSessionCreate,
    MockSessionOut,
    MockSessionSummaryOut,
    MockSessionTurnRequest,
)
from app.interview.vector_store import HybridIndexManager
from app.resume.schemas import OriginalLayoutDocument, ResumeStructuredData

logger = logging.getLogger(__name__)

# 模拟面试标准五阶段流转顺序
STAGES: tuple[str, ...] = ("intro", "resume_deep_dive", "fundamentals", "system_design", "wrap_up")

# 各阶段前端展示及 Prompt 上下文中文标签
STAGE_LABELS: dict[str, str] = {
    "intro": "1. 自我介绍与技术栈摸底",
    "resume_deep_dive": "2. 简历项目深挖追问",
    "fundamentals": "3. 高频八股 & JD 核心考察",
    "system_design": "4. 高并发 / AI 场景设计",
    "wrap_up": "5. 面试总结与复盘",
}

# 面试官人设风格提示词映射（保持原 Prompt 文本不动）
STYLE_PROMPTS: dict[str, str] = {
    "strict_bytedance": "字节跳动资深面试官风格：抓工程细节与边界条件极严，连追 2~3 层「为什么/极端情况怎么兜底」。",
    "system_architect": "大厂系统架构师风格：关注吞吐量、高可用容错、Trade-off 权衡与可观测性落地。",
    "friendly_mentor": "引导式资深导师风格：先肯定亮点，再温和切入深度追问，帮助候选人补齐表达漏洞。",
}


def _now_iso() -> str:
    """返回当前 UTC 时间的 ISO-8601 字符串，用于记录每轮对话时间戳。"""
    return datetime.now(timezone.utc).isoformat()


def _format_sse(payload: dict) -> str:
    """将事件载荷序列化为标准 SSE ``data: ...\\n\\n`` 文本帧。"""
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _extract_resume_context(version: ResumeVersion | None) -> str:
    """从绑定的简历版本中提取目标岗位、技能与近期项目要点；结构化数据缺失时回退原版版面文本。"""
    if version is None:
        return "（本次未绑定具体简历版本，按目标方向常规考察）"
    parts: list[str] = [f"简历版本：{version.version_name}"]
    try:
        structured = ResumeStructuredData.model_validate(json.loads(version.structured_json or "{}"))
        if structured.profile.title:
            parts.append(f"目标岗位：{structured.profile.title}")
        if structured.profile.summary:
            parts.append(f"个人总结：{structured.profile.summary}")
        if structured.skills:
            parts.append("技能：" + "；".join(s.text for s in structured.skills[:8]))
        for exp in (structured.projects + structured.experiences)[:4]:
            bullets = "；".join(b.text for b in exp.bullets[:4])
            parts.append(f"经历/项目：《{exp.organization} - {exp.role}》({exp.tech_stack})：{bullets}")
    except (json.JSONDecodeError, ValueError):
        pass

    if len(parts) <= 1:
        try:
            raw_orig = json.loads(version.original_layout_json or "{}")
            if isinstance(raw_orig, dict) and "source_type" in raw_orig:
                orig = OriginalLayoutDocument.model_validate(raw_orig)
                texts = [b.text.strip() for p in orig.pages for b in p.blocks if not b.hidden and b.text.strip()]
                if texts:
                    parts.append("\n".join(texts[:24]))
        except (json.JSONDecodeError, ValueError):
            pass
    return "\n".join(parts)[:2400]


def _parse_transcript(raw: str | None) -> list[InterviewTurn]:
    """安全反序列化会话 ``transcript_json`` 对话记录列表，解析异常时返回空列表。"""
    if not raw:
        return []
    try:
        arr = json.loads(raw)
        if isinstance(arr, list):
            return [InterviewTurn.model_validate(item) for item in arr]
    except (json.JSONDecodeError, ValueError):
        pass
    return []


def _parse_scores(raw: str | None) -> InterviewScores:
    """安全反序列化五维评分 JSON，解析异常时返回默认全零分对象。"""
    if not raw:
        return InterviewScores()
    try:
        return InterviewScores.model_validate(json.loads(raw))
    except (json.JSONDecodeError, ValueError):
        return InterviewScores()


def _compute_overall(scores: InterviewScores) -> float | None:
    """基于非零维度的算术平均值计算综合得分（保留 1 位小数），全零时返回 ``None``。"""
    vals = [
        scores.project_depth,
        scores.fundamentals,
        scores.system_design,
        scores.ai_engineering,
        scores.communication,
    ]
    non_zero = [v for v in vals if v > 0]
    if not non_zero:
        return None
    return round(sum(non_zero) / len(non_zero), 1)


def to_session_out(db: Session, row: MockInterviewSession) -> MockSessionOut:
    """聚合会话主记录、关联简历/JD/专项知识点标题及本场沉淀的错题列表，构建完整会话视图。"""
    rv = db.get(ResumeVersion, row.resume_version_id) if row.resume_version_id else None
    job = db.get(JobPosting, row.job_posting_id) if row.job_posting_id else None
    focus = db.get(KnowledgeItem, row.focus_knowledge_item_id) if row.focus_knowledge_item_id else None
    wrongs = (
        db.query(WrongQuestion)
        .filter(WrongQuestion.session_id == row.id)
        .order_by(WrongQuestion.id.desc())
        .all()
    )
    return MockSessionOut(
        id=row.id,
        resume_version_id=row.resume_version_id,
        resume_version_name=rv.version_name if rv else "",
        job_posting_id=row.job_posting_id,
        job_title=job.title if job else "",
        job_company=job.company if job else "",
        focus_knowledge_item_id=row.focus_knowledge_item_id,
        focus_knowledge_title=focus.title if focus else "",
        track=row.track,
        mode=row.mode,
        style=row.style,
        current_stage=row.current_stage,
        status=row.status,
        turn_count=row.turn_count,
        transcript=_parse_transcript(row.transcript_json),
        scores=_parse_scores(row.scores_json),
        overall_score=row.overall_score,
        summary_md=row.summary_md,
        wrong_questions=[_to_wrong_out(w) for w in wrongs],
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def list_mock_sessions(db: Session, limit: int = 30) -> list[MockSessionSummaryOut]:
    """按最新创建倒序返回历史模拟面试摘要列表（限制在 1~100 条）。"""
    rows = (
        db.query(MockInterviewSession)
        .order_by(MockInterviewSession.id.desc())
        .limit(max(1, min(limit, 100)))
        .all()
    )
    out: list[MockSessionSummaryOut] = []
    for row in rows:
        rv = db.get(ResumeVersion, row.resume_version_id) if row.resume_version_id else None
        job = db.get(JobPosting, row.job_posting_id) if row.job_posting_id else None
        out.append(
            MockSessionSummaryOut(
                id=row.id,
                resume_version_name=rv.version_name if rv else "",
                job_label=f"{job.company} · {job.title}" if job else "",
                track=row.track,
                mode=row.mode,
                style=row.style,
                current_stage=row.current_stage,
                status=row.status,
                turn_count=row.turn_count,
                overall_score=row.overall_score,
                created_at=row.created_at,
                updated_at=row.updated_at,
            )
        )
    return out


def get_mock_session(db: Session, session_id: int) -> MockSessionOut:
    """根据 ID 获取模拟面试会话详情，不存在则抛出 404。"""
    row = db.get(MockInterviewSession, session_id)
    if row is None:
        raise HTTPException(status_code=404, detail="模拟面试会话不存在")
    return to_session_out(db, row)


def delete_mock_session(db: Session, session_id: int) -> None:
    """删除指定模拟面试会话记录。"""
    row = db.get(MockInterviewSession, session_id)
    if row is None:
        raise HTTPException(status_code=404, detail="模拟面试会话不存在")
    db.delete(row)
    db.commit()


def _deterministic_opening_question(
    *,
    stage: str,
    track: str,
    rv: ResumeVersion | None,
    job: JobPosting | None,
    focus: KnowledgeItem | None,
) -> str:
    """生成无需 LLM 的确定性面试开场提问（专项练题、项目深挖或常规自我介绍）。"""
    if focus is not None:
        return (
            f"你好！我们今天直接切入高频专项追问：**「{focus.title}」**。\n\n"
            f"请你用真实线上工程视角先讲讲：它的核心底层原理是什么？如果并发流量突然放大或遇到异常边界，你会怎么兜底？"
        )
    job_hint = f"（目标岗位：{job.company} · {job.title}）" if job else ""
    if stage == "resume_deep_dive":
        rv_hint = f"《{rv.version_name}》" if rv else "你的简历"
        return (
            f"你好，欢迎参加本场技术模拟面{job_hint}。我已经读过{rv_hint}。\n\n"
            "请先花 1 分钟重点介绍你最核心的一段高并发后端或 AI 工程项目：业务背景、核心架构链路以及你亲自解决的最棘手问题。"
        )
    role_label = "AI 应用 / 大模型工程" if track == "ai_app" else "Java 高并发后端开发"
    return (
        f"你好，欢迎参加本次 {role_label} 模拟面试{job_hint}。\n\n"
        "请先做一个 1 分钟的自我介绍，并重点点出你最有把握的两个核心技术栈或代表项目，我们随后进入项目深挖环节。"
    )


async def create_mock_session(
    db: Session,
    ai_service,
    payload: MockSessionCreate,
) -> MockSessionOut:
    """创建新模拟面试会话：校验关联简历与 JD，确定初始阶段并生成首轮面试官提问。"""
    rv = db.get(ResumeVersion, payload.resume_version_id) if payload.resume_version_id else None
    if payload.resume_version_id is not None and rv is None:
        raise HTTPException(status_code=404, detail="关联简历版本不存在")

    job = db.get(JobPosting, payload.job_posting_id) if payload.job_posting_id else None
    if payload.job_posting_id is not None and job is None:
        raise HTTPException(status_code=404, detail="关联目标岗位 JD 不存在")

    focus = db.get(KnowledgeItem, payload.focus_knowledge_item_id) if payload.focus_knowledge_item_id else None

    if focus is not None:
        initial_stage = "fundamentals"
    elif payload.mode in ("resume_deep_dive", "fundamentals", "system_design"):
        initial_stage = payload.mode
    else:
        initial_stage = "intro"

    opening = _deterministic_opening_question(
        stage=initial_stage,
        track=payload.track,
        rv=rv,
        job=job,
        focus=focus,
    )

    if _ai_available(ai_service) and focus is None:
        resume_ctx = _extract_resume_context(rv)
        jd_ctx = f"{job.company} · {job.title}\n{job.jd_text[:1500]}" if job else "（未绑定特定 JD）"
        prompt = (
            f"你正在扮演技术面试官（{STYLE_PROMPTS.get(payload.style, '')}）。\n"
            f"当前阶段：{STAGE_LABELS.get(initial_stage, initial_stage)}。\n"
            f"候选人简历信息：\n{resume_ctx}\n\n"
            f"目标岗位 JD：\n{jd_ctx}\n\n"
            "请直接输出一句自然、专业、贴合当前阶段与简历/JD 特色的开场提问（120字以内，不要多余寒暄）。"
        )
        try:
            generated = (await ai_service.chat_completion([{"role": "user", "content": prompt}], tier="primary", temperature=0.4)).strip()
            if generated:
                opening = generated
        except AIServiceError as exc:
            logger.warning("Mock interview opening generation fell back cleanly: %s", exc)

    first_turn = InterviewTurn(
        id=uuid.uuid4().hex[:10],
        role="interviewer",
        stage=initial_stage,
        content=opening,
        created_at=_now_iso(),
    )
    row = MockInterviewSession(
        resume_version_id=rv.id if rv else None,
        job_posting_id=job.id if job else None,
        focus_knowledge_item_id=focus.id if focus else None,
        track=payload.track,
        mode=payload.mode,
        style=payload.style,
        current_stage=initial_stage,
        status="active",
        turn_count=1,
        transcript_json=json.dumps([first_turn.model_dump()], ensure_ascii=False),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return to_session_out(db, row)


def _deterministic_evaluate_answer(
    *,
    question: str,
    answer: str,
    stage: str,
    matched_item: KnowledgeItem | None,
    ideal_ref: str,
) -> dict:
    """启发式离线评分基线：结合回答字数与核心技术词命中数估算得分、短板提示与参考要点。"""
    ans_clean = (answer or "").strip()
    length = len(ans_clean)
    tech_hits = len(
        re.findall(
            r"(redis|lua|mysql|mvcc|readview|b\+tree|redlock|watchdog|kafka|rag|rerank|bm25|rrf|agent|mcp|kv|qps|cas|aqs|jvm|g1|zgc|tcp|time_wait|幂等|原子|回滚|索引|锁|缓存|切分|并发)",
            ans_clean.lower(),
        )
    )
    if length < 15:
        score = 45.0
        weakness = "回答过短，缺少底层原理阐述与工程边界兜底细节。"
    elif length < 55 and tech_hits < 2:
        score = 62.0
        weakness = "回答偏概念罗列，未提及并发冲突防护、失败重试或线上量化指标。"
    else:
        score = min(94.0, round(68.0 + min(18.0, tech_hits * 4.5) + min(8.0, length / 35.0), 1))
        weakness = "整体逻辑清晰，可进一步补充极端宕机兜底与压测指标对比。" if score < 85 else ""

    dim_key_map = {
        "intro": "communication",
        "resume_deep_dive": "project_depth",
        "fundamentals": "fundamentals",
        "system_design": "system_design",
    }
    target_dim = dim_key_map.get(stage, "fundamentals")
    dim_scores = {
        target_dim: score,
        "communication": round(min(95.0, max(55.0, score * 0.96)), 1),
    }
    if any(k in (question + ans_clean).lower() for k in ("rag", "agent", "rerank", "embedding", "llm", "mcp", "kv")):
        dim_scores["ai_engineering"] = score

    ideal = ideal_ref.strip() or (
        f"① 先讲清「{matched_item.title}」的底层数据结构与状态流转；"
        "② 分析高并发或异常切换下的数据不一致/性能瓶颈根因；"
        "③ 给出生产级兜底方案与监控/幂等防重手段。"
        if matched_item
        else "建议采用「核心结论 -> 底层原理 -> 极端边界兜底 -> 量化效果」四段式作答。"
    )
    return {
        "score": score,
        "dimension_scores": dim_scores,
        "weakness_note": weakness,
        "ideal_answer": ideal[:600],
    }


def _next_stage(current_stage: str, stage_answer_count: int, mode: str, explicit_next: bool) -> str:
    """五阶段状态机流转判定：决定留在当前阶段继续深挖、推进下一阶段或收尾至 ``wrap_up``。"""
    # 专项模式（非 mixed）下若未手动切阶段，则连续作答满 4 题后直接收尾总结
    if mode in ("resume_deep_dive", "fundamentals", "system_design") and not explicit_next:
        if stage_answer_count >= 4:
            return "wrap_up"
        return current_stage

    try:
        idx = STAGES.index(current_stage)
    except ValueError:
        return "wrap_up"
    if idx >= len(STAGES) - 1:
        return "wrap_up"
    if explicit_next:
        return STAGES[idx + 1]

    # 混合模式下各阶段默认轮次配额：自我介绍 1 轮，项目深挖/八股/系统设计各 2 轮
    limits = {"intro": 1, "resume_deep_dive": 2, "fundamentals": 2, "system_design": 2}
    if stage_answer_count >= limits.get(current_stage, 2):
        return STAGES[idx + 1]
    return current_stage


def _build_deterministic_followup(
    *,
    next_stage: str,
    prev_question: str,
    answer: str,
    weakness_note: str,
    knowledge_pool: list[KnowledgeItem],
    job: JobPosting | None,
    rv: ResumeVersion | None,
) -> str:
    """根据下一阶段与待抽查知识池构造离线确定性追问或收尾结语。"""
    if next_stage == "wrap_up":
        return (
            "本轮所有面试环节已结束，我已根据你在项目深度、高频八股与系统设计上的表现生成五维评分及复盘建议。\n\n"
            "右侧已为你自动沉淀薄弱错题与满分参考话术，可以针对薄弱点继续点击复盘或发起专项追问。"
        )
    if next_stage == "resume_deep_dive":
        rv_name = rv.version_name if rv else "你的简历"
        return (
            f"收到，我们深入聊聊{rv_name}里的核心项目。\n\n"
            "如果上线后流量翻 5 倍、或者核心依赖（Redis / DB / 下游大模型）突发超时不可用，你的架构里哪一环最先撑不住？你是怎么做限流降级与数据一致性兜底的？"
        )
    if next_stage == "fundamentals":
        if knowledge_pool:
            top = knowledge_pool[0]
            return (
                f"接下来考察一道高频核心考点：**「{top.title}」**。\n\n"
                "请结合底层原理说说它最核心的触发条件或一致性保障机制是什么？面试中容易被追问的坑在哪里？"
            )
        return "接下来进入高频八股抽查：请详细讲讲 MySQL InnoDB 的 MVCC + Next-Key Lock 各自解决什么问题，什么场景下依然会遇到锁冲突或死锁？"
    if next_stage == "system_design":
        if job and any(k in job.jd_text.lower() for k in ("rag", "agent", "llm", "ai")):
            return (
                f"结合 {job.company} 目标岗位，做一个场景设计题：\n\n"
                "如果要从零搭建一套支持企业级精准问答与 Tool Use 的 RAG + Agent 系统，如何把检索召回率从 60% 提到 90% 以上？模型幻觉和工具死循环怎么防？"
            )
        return (
            "最后一道系统设计场景题：\n\n"
            "请设计一个支持 5 万 QPS 的高并发抢购/秒杀系统：从网关削峰、Redis Lua 原子预扣库存、到 MQ 异步落库与对账回补，请拆解每个环节防超卖和防少卖的方案。"
        )
    return f"继续追问上一题的关键细节（{weakness_note or '请结合具体工程参数展开'}）：如果出现网络分区或进程异常退出，你的方案会丢数据还是重复执行？"


def _build_wrap_up_summary(
    *,
    session: MockInterviewSession,
    scores: InterviewScores,
    overall: float | None,
    wrongs: list[WrongQuestion],
    job: JobPosting | None,
) -> str:
    """生成 Markdown 格式的模拟面试复盘报告（汇总五维得分及本场自动沉淀的错题列表）。"""
    lines = [
        f"## 模拟面试复盘报告（综合分：{overall or 75} / 100）",
        f"- **考察方向**：`{session.track}` | **面试风格**：`{session.style}`"
        + (f" | **绑定岗位**：{job.company} · {job.title}" if job else ""),
        f"- **五维能力评估**：项目深度 `{scores.project_depth}` · 八股基础 `{scores.fundamentals}` · 高并发设计 `{scores.system_design}` · AI/RAG `{scores.ai_engineering}` · 表达条理 `{scores.communication}`",
    ]
    if wrongs:
        lines.append("\n### 本次暴露薄弱点（已自动沉淀至错题本）")
        for w in wrongs:
            lines.append(f"- **{w.title}**（得分 {w.score}）：{w.weakness_note}")
    else:
        lines.append("\n### 总体评价\n各环节回答较为扎实，未触发低分错题告警，建议继续刷高星未掌握题巩固边界案例。")
    return "\n".join(lines)


async def _evaluate_unscored_turns(
    db: Session,
    ai_service,
    index_manager: HybridIndexManager | None,
    embedder: EmbeddingService | None,
    session: MockInterviewSession,
    transcript: list[InterviewTurn],
) -> InterviewScores:
    """整场结束时统一评估所有尚未打分的候选人回答，回填逐题得分/点评、五维雷达与错题本。"""
    focus = db.get(KnowledgeItem, session.focus_knowledge_item_id) if session.focus_knowledge_item_id else None
    scores = _parse_scores(session.scores_json)
    eval_ai_failed = False
    last_interviewer_q = "请介绍你的核心项目与技术栈"
    updated_any = False

    for turn in transcript:
        if turn.role == "interviewer":
            last_interviewer_q = turn.content
            continue
        if turn.score is not None:
            continue

        updated_any = True
        matched_item = focus
        ideal_ref = focus.content_md[:500] if focus else ""
        if index_manager is not None and embedder is not None:
            q_vec = await embedder.embed_query(last_interviewer_q)
            rag_hits = index_manager.hybrid_search(db, last_interviewer_q, q_vec, track=session.track, top_k=2)
            matched_item = focus or (db.get(KnowledgeItem, rag_hits[0].knowledge_item_id) if rag_hits else None)
            if rag_hits:
                ideal_ref = rag_hits[0].parent_text[:500]

        eval_result = _deterministic_evaluate_answer(
            question=last_interviewer_q,
            answer=turn.content,
            stage=turn.stage,
            matched_item=matched_item,
            ideal_ref=ideal_ref,
        )
        if _ai_available(ai_service) and not eval_ai_failed:
            eval_prompt = (
                "你是大厂严格技术面试评分官。请评估候选人本轮作答并严格返回 JSON：\n"
                '{"score": 78, "dimension": "project_depth|fundamentals|system_design|ai_engineering|communication", '
                '"weakness_note": "一句话指出缺失的核心工程点或错误点（高分则写可加强细节）", '
                '"ideal_answer": "150字以内的面试官满分参考回答要点"}\n\n'
                f"【当前面试阶段】：{STAGE_LABELS.get(turn.stage, turn.stage)}\n"
                f"【面试官提问】：{last_interviewer_q[:800]}\n"
                f"【知识库参考依据】：{ideal_ref[:800]}\n"
                f"【候选人回答】：{turn.content[:1500]}"
            )
            try:
                raw_eval = await ai_service.chat_completion(
                    [{"role": "user", "content": eval_prompt}],
                    tier="fast",
                    temperature=0.2,
                    response_format={"type": "json_object"},
                )
                fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", raw_eval, flags=re.DOTALL)
                parsed = json.loads(fence.group(1) if fence else raw_eval)
                raw_sc = float(parsed.get("score", eval_result["score"]))
                sc = round(max(0.0, min(100.0, raw_sc)), 1)
                dim = str(parsed.get("dimension") or "fundamentals")
                if dim not in ("project_depth", "fundamentals", "system_design", "ai_engineering", "communication"):
                    dim = "fundamentals"
                eval_result = {
                    "score": sc,
                    "dimension_scores": {dim: sc, "communication": round(min(96.0, sc * 0.96), 1)},
                    "weakness_note": str(parsed.get("weakness_note") or eval_result["weakness_note"])[:400],
                    "ideal_answer": str(parsed.get("ideal_answer") or eval_result["ideal_answer"])[:650],
                }
            except (AIServiceError, ValueError, TypeError, json.JSONDecodeError) as exc:
                eval_ai_failed = isinstance(exc, AIServiceError)
                logger.warning("Wrap-up batch evaluation fell back to heuristic: %s", exc)

        turn.score = eval_result["score"]
        turn.weakness_note = eval_result["weakness_note"]
        turn.ideal_answer = eval_result["ideal_answer"]
        turn.matched_knowledge_item_id = matched_item.id if matched_item else None
        turn.matched_knowledge_title = matched_item.title if matched_item else ""

        for dim_name, dim_val in eval_result["dimension_scores"].items():
            prev_val = getattr(scores, dim_name, 0.0)
            blended = round((prev_val + dim_val) / 2.0, 1) if prev_val > 0 else round(float(dim_val), 1)
            setattr(scores, dim_name, blended)

        # 低分错题统一在整场结束时沉淀：得分 < 70 写入错题本并下调掌握度
        if eval_result["score"] < 70.0:
            db.add(
                WrongQuestion(
                    knowledge_item_id=matched_item.id if matched_item else None,
                    session_id=session.id,
                    title=matched_item.title if matched_item else last_interviewer_q[:80],
                    track=session.track,
                    category=matched_item.category if matched_item else "模拟面试错题沉淀",
                    question_text=last_interviewer_q,
                    user_answer=turn.content,
                    ideal_answer=eval_result["ideal_answer"],
                    weakness_note=eval_result["weakness_note"],
                    score=eval_result["score"],
                    review_count=0,
                    resolved=False,
                )
            )
            if matched_item is not None:
                matched_item.mastery = "unmastered" if eval_result["score"] < 55.0 else "fuzzy"
        elif matched_item is not None and matched_item.mastery == "unmastered" and eval_result["score"] >= 82.0:
            matched_item.mastery = "fuzzy"

    if updated_any:
        session.scores_json = scores.model_dump_json()
        session.overall_score = _compute_overall(scores)
        session.transcript_json = json.dumps([t.model_dump() for t in transcript], ensure_ascii=False)
    return scores


async def stream_mock_turn_sse(
    db: Session,
    ai_service,
    index_manager: HybridIndexManager,
    embedder: EmbeddingService,
    session_id: int,
    payload: MockSessionTurnRequest,
) -> AsyncIterator[str]:
    """处理模拟面试单轮交互（``answer`` / ``next_stage`` / ``hint``）并流式推送 SSE 评估与追问。

    关键流程：
    1. 若为 ``hint`` 请求：不推进对话轮次，直接流式返回 3 条关键词思路提示；
    2. 对上一轮面试官提问执行混合 RAG 检索，定位参考知识点 ``matched_item``；
    3. 若候选人提交作答：先算确定性基线分，AI 就绪时叠加快速 LLM 评分，更新五维滚动均分；
       若得分 ``< 70`` 则自动写入 ``WrongQuestion`` 错题本并下调掌握度，推送 ``type="evaluation"`` 事件；
    4. 依据状态机计算 ``next_stage``，从未考察的高星未掌握题池抽题并流式生成下一轮追问；
    5. 若步入 ``wrap_up`` 阶段，将状态置为 ``completed`` 并生成总结报告，最后发送 ``type="done"``。
    """
    session = db.get(MockInterviewSession, session_id)
    if session is None:
        yield _format_sse({"type": "error", "message": "模拟面试会话不存在"})
        return

    transcript = _parse_transcript(session.transcript_json)
    last_interviewer = next((t for t in reversed(transcript) if t.role == "interviewer"), None)
    prev_question = last_interviewer.content if last_interviewer else "请介绍你的核心项目与技术栈"

    if payload.action == "hint":
        hint_text = (
            "💡 **高分回答思路提示**：\n"
            "1. **先给核心结论**：一句话点明底层机制或技术选型原因；\n"
            "2. **拆解核心流程与数据结构**：讲清关键字段、状态流转或算法阶段；\n"
            "3. **主动补工程兜底**：高并发压测瓶颈、幂等/原子性与极端故障降级。"
        )
        if _ai_available(ai_service):
            try:
                generated_hint = await ai_service.chat_completion(
                    [
                        {
                            "role": "user",
                            "content": f"候选人被问到：「{prev_question}」，一时卡壳，请用 3 条简明扼要中文关键词思路提示（总计不超过120字，不要替他完整写出整段答案）：",
                        }
                    ],
                    tier="fast",
                    temperature=0.3,
                )
                if generated_hint.strip():
                    hint_text = f"💡 **思路提示**：\n{generated_hint.strip()}"
            except AIServiceError:
                pass
        yield _format_sse({"type": "delta", "content": hint_text})
        yield _format_sse({"type": "done", "clean_reply": hint_text, "is_hint": True})
        return

    if session.status == "completed":
        done_msg = "该场模拟面试已总结结束，可切换查看历史复盘报告或发起新会话。"
        yield _format_sse({"type": "delta", "content": done_msg})
        yield _format_sse({"type": "done", "clean_reply": done_msg, "session": to_session_out(db, session).model_dump(mode="json")})
        return

    rv = db.get(ResumeVersion, session.resume_version_id) if session.resume_version_id else None
    job = db.get(JobPosting, session.job_posting_id) if session.job_posting_id else None
    focus = db.get(KnowledgeItem, session.focus_knowledge_item_id) if session.focus_knowledge_item_id else None

    # 使用混合检索为上一轮提问匹配最相关的标准知识点与参考原文，用于作答评分与错题绑定
    q_vec = await embedder.embed_query(prev_question)
    rag_hits = index_manager.hybrid_search(db, prev_question, q_vec, track=session.track, top_k=2)
    matched_item = focus or (db.get(KnowledgeItem, rag_hits[0].knowledge_item_id) if rag_hits else None)
    ideal_ref = rag_hits[0].parent_text[:500] if rag_hits else (focus.content_md[:500] if focus else "")

    answer_text = payload.answer_text.strip()
    if payload.action == "answer" and answer_text:
        # 面试进行中不打分、不弹点评、不入错题本（保留到整场结束统一评估），每轮省去 1 次大模型调用提速一倍
        cand_turn = InterviewTurn(
            id=uuid.uuid4().hex[:10],
            role="candidate",
            stage=session.current_stage,
            content=answer_text,
            duration_sec=payload.duration_sec,
            score=None,
            weakness_note="",
            ideal_answer="",
            matched_knowledge_item_id=focus.id if focus else None,
            matched_knowledge_title=focus.title if focus else "",
            created_at=_now_iso(),
        )
        transcript.append(cand_turn)
        yield _format_sse({"type": "answer_recorded", "turn": cand_turn.model_dump()})

    stage_answers = sum(
        1 for t in transcript if t.role == "candidate" and t.stage == session.current_stage
    )
    next_stage = _next_stage(
        session.current_stage,
        stage_answers,
        session.mode,
        payload.action == "next_stage",
    )
    session.current_stage = next_stage

    # 构造同赛道优先考点池：未掌握优先 > 展示星级高优先 > 近期高频优先，并排除本场已问过的考点
    asked_titles = {t.matched_knowledge_title for t in transcript if t.matched_knowledge_title}
    pool_q = db.query(KnowledgeItem).filter(KnowledgeItem.track == session.track).all()
    pool_q.sort(
        key=lambda x: (
            0 if x.mastery != "mastered" else 1,
            -(x.manual_star_override if x.manual_star_override is not None else x.computed_star),
            -x.recent_freq,
        )
    )
    unasked_pool = [it for it in pool_q if it.title not in asked_titles] or pool_q

    followup_text = ""
    if _ai_available(ai_service) and next_stage != "wrap_up":
        resume_ctx = _extract_resume_context(rv)
        jd_ctx = f"{job.company} · {job.title}\n{job.jd_text[:1200]}" if job else "无绑定 JD"
        recent_history = "\n".join(
            f"[{'面试官' if t.role == 'interviewer' else '候选人'}] {t.content[:400]}"
            for t in transcript[-6:]
        )
        top_kb = unasked_pool[0].title if unasked_pool else ""
        followup_prompt = (
            f"你是面试官（{STYLE_PROMPTS.get(session.style, '')}）。\n"
            f"即将进入或停留在阶段：**{STAGE_LABELS.get(next_stage, next_stage)}**。\n"
            f"【简历摘要】\n{resume_ctx[:1200]}\n"
            f"【目标 JD】\n{jd_ctx}\n"
            + (f"【优先抽查高频知识考点】：{top_kb}\n" if next_stage == "fundamentals" and top_kb else "")
            + f"【近期对话】\n{recent_history}\n\n"
            "请结合候选人刚才回答里的细节（或切入当前阶段主问题），直接流式说出下一句犀利具体的面试追问（120字以内，一次只问一个焦点）。"
        )
        try:
            async for delta in ai_service.stream_chat_completion(
                [{"role": "user", "content": followup_prompt}], tier="primary", temperature=0.4
            ):
                followup_text += delta
                yield _format_sse({"type": "delta", "content": delta})
        except AIServiceError as exc:
            logger.warning("Mock interview followup stream failed, using deterministic question: %s", exc)

    if not followup_text.strip():
        followup_text = _build_deterministic_followup(
            next_stage=next_stage,
            prev_question=prev_question,
            answer=answer_text,
            weakness_note="",
            knowledge_pool=unasked_pool,
            job=job,
            rv=rv,
        )
        yield _format_sse({"type": "delta", "content": followup_text})

    interviewer_turn = InterviewTurn(
        id=uuid.uuid4().hex[:10],
        role="interviewer",
        stage=next_stage,
        content=followup_text.strip(),
        matched_knowledge_item_id=(
            unasked_pool[0].id if next_stage == "fundamentals" and unasked_pool else None
        ),
        matched_knowledge_title=(
            unasked_pool[0].title if next_stage == "fundamentals" and unasked_pool else ""
        ),
        created_at=_now_iso(),
    )
    transcript.append(interviewer_turn)
    session.transcript_json = json.dumps([t.model_dump() for t in transcript], ensure_ascii=False)
    session.turn_count = len(transcript)

    if next_stage == "wrap_up":
        session.status = "completed"
        final_scores = await _evaluate_unscored_turns(
            db, ai_service, index_manager, embedder, session, transcript
        )
        session.transcript_json = json.dumps([t.model_dump() for t in transcript], ensure_ascii=False)
        if session.overall_score is None:
            session.overall_score = _compute_overall(final_scores)
        db.flush()
        wrongs = db.query(WrongQuestion).filter(WrongQuestion.session_id == session.id).all()
        session.summary_md = _build_wrap_up_summary(
            session=session,
            scores=final_scores,
            overall=session.overall_score,
            wrongs=wrongs,
            job=job,
        )

    db.commit()
    db.refresh(session)
    session_out = to_session_out(db, session)
    yield _format_sse(
        {
            "type": "done",
            "clean_reply": interviewer_turn.content,
            "session": session_out.model_dump(mode="json"),
        }
    )


async def finish_mock_session(
    db: Session,
    ai_service,
    session_id: int,
    *,
    index_manager: HybridIndexManager | None = None,
    embedder: EmbeddingService | None = None,
) -> MockSessionOut:
    """结束模拟面试会话：先对整场未评分回答统一结合 RAG 打分与沉淀错题，再持久化复盘报告。"""
    session = db.get(MockInterviewSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="模拟面试会话不存在")

    transcript = _parse_transcript(session.transcript_json)
    scores = await _evaluate_unscored_turns(
        db, ai_service, index_manager, embedder, session, transcript
    )
    if session.overall_score is None:
        # 若全程未作答或部分维度尚无评分，则用已答题平均分（或默认 72.0）填充空白维度
        cand_scores = [t.score for t in transcript if t.role == "candidate" and t.score is not None]
        avg = round(sum(cand_scores) / len(cand_scores), 1) if cand_scores else 72.0
        for dim in ("project_depth", "fundamentals", "system_design", "ai_engineering", "communication"):
            if getattr(scores, dim, 0.0) <= 0.0:
                setattr(scores, dim, avg)
        session.scores_json = scores.model_dump_json()
        session.overall_score = _compute_overall(scores)
    db.flush()

    job = db.get(JobPosting, session.job_posting_id) if session.job_posting_id else None
    wrongs = db.query(WrongQuestion).filter(WrongQuestion.session_id == session.id).all()
    summary = _build_wrap_up_summary(
        session=session,
        scores=scores,
        overall=session.overall_score,
        wrongs=wrongs,
        job=job,
    )

    if _ai_available(ai_service):
        transcript = _parse_transcript(session.transcript_json)
        conv = "\n".join(f"[{t.role}] {t.content[:350]}" for t in transcript[-10:])
        try:
            ai_summary = await ai_service.chat_completion(
                [
                    {
                        "role": "user",
                        "content": (
                            f"请基于以下模拟面试对话与当前五维得分（综合分 {session.overall_score}），"
                            f"生成一份精炼 Markdown 面试复盘报告（包含：优势亮点、重点漏洞整改建议、下次面试前必背 3 个考点）：\n\n{conv}"
                        ),
                    }
                ],
                tier="primary",
                temperature=0.3,
            )
            if ai_summary.strip():
                summary = ai_summary.strip()
        except AIServiceError as exc:
            logger.warning("Mock interview summary generation used deterministic template: %s", exc)

    session.summary_md = summary
    session.current_stage = "wrap_up"
    session.status = "completed"
    db.commit()
    db.refresh(session)
    return to_session_out(db, session)
