"""面试知识库、混合 RAG 问答与模拟面试 FastAPI 路由层（统一挂载前缀 ``/api/interview``）。

接口分组：
- **知识点管理**：列表筛选、详情查看、增删改、批量删除、AI 深度扩写及一键导入 Top 200 种子题库；
- **多源导入与同步**：预设 GitHub 八股仓库列表、单仓/全仓同步、牛客面经智能拆解及本地文档导入；
- **混合 RAG 检索引擎**：运行状态探测（``/rag/status``）、两阶段混合检索（``/rag/search``）及 SSE 流式问答（``/rag/chat``）；
- **错题本**：错题记录增删改查；
- **模拟面试与语音**：会话创建/列表/详情/删除、SSE 单轮作答与追问（``/sessions/{id}/turn``）、收尾复盘及 TTS/STT 语音接口。
"""

import asyncio
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.ai_service import build_ai_service, get_or_create_ai_config
from app.core.models import KnowledgeChunk
from app.interview.embeddings import EmbeddingService
from app.interview.ingest import (
    import_local_document,
    import_nowcoder_experience,
    list_repo_presets,
    sync_all_preset_repos,
    sync_markdown_repo,
)
from app.interview.knowledge_service import (
    batch_delete_knowledge_items,
    create_knowledge_item,
    create_wrong_question,
    delete_knowledge_item,
    delete_wrong_question,
    expand_knowledge_item,
    get_knowledge_detail,
    list_knowledge_items,
    list_wrong_questions,
    seed_starter_knowledge,
    stream_rag_chat_sse,
    update_knowledge_item,
    update_wrong_question,
)
from app.interview.schemas import (
    BatchDeleteKnowledgeRequest,
    BatchDeleteKnowledgeResult,
    KnowledgeItemCreate,
    KnowledgeItemDetailOut,
    KnowledgeItemUpdate,
    KnowledgeListOut,
    MockSessionCreate,
    MockSessionOut,
    MockSessionSummaryOut,
    MockSessionTurnRequest,
    NowcoderImportRequest,
    NowcoderImportResult,
    RagChatRequest,
    RagChunkHit,
    RagSearchRequest,
    RagStatusOut,
    RepoBatchSyncResult,
    RepoPresetOut,
    RepoSyncRequest,
    RepoSyncResult,
    SeedStarterResult,
    VoiceTtsRequest,
    WrongQuestionCreate,
    WrongQuestionOut,
    WrongQuestionUpdate,
)
from app.interview.session_service import (
    create_mock_session,
    delete_mock_session,
    finish_mock_session,
    get_mock_session,
    list_mock_sessions,
    stream_mock_turn_sse,
)
from app.interview.vector_store import HybridIndexManager
from app.interview.voice_service import (
    VoiceServiceError,
    get_voice_runtime_status,
    synthesize_tts_audio,
    transcribe_stt_audio,
    warmup_sensevoice_background,
)


def _get_db(request: Request):
    """请求级 SQLAlchemy 会话依赖，确保响应结束后自动关闭连接。"""
    session_local = request.app.state.session_local
    db = session_local()
    try:
        yield db
    finally:
        db.close()


def _get_index_manager(request: Request) -> HybridIndexManager:
    """从全局应用状态获取共享的 ``HybridIndexManager`` 实例。"""
    return request.app.state.hybrid_index


def _get_embedder(request: Request, db: Session) -> EmbeddingService:
    """结合当前数据库 AI 配置动态构造向量化服务实例。"""
    cfg = get_or_create_ai_config(db)
    return EmbeddingService.from_ai_config(
        cfg,
        request.app.state.secret_box,
        models_dir=request.app.state.settings.models_dir,
    )


def _get_reranker(request: Request):
    """获取应用启动时注册的 Cross-Encoder 精排器实例（未启用时返回 ``None``）。"""
    return getattr(request.app.state, "reranker", None)


def get_interview_ai_dep(request: Request, db: Session = Depends(_get_db)):
    """构建供知识库扩展、面经拆解与模拟面试使用的 AI 服务客户端。"""
    return build_ai_service(db, request.app.state.secret_box)


interview_router = APIRouter(prefix="/api/interview", tags=["interview"])


@interview_router.get("/knowledge", response_model=KnowledgeListOut)
def api_list_knowledge(
    track: str | None = None,
    category: str | None = None,
    source_tag: str | None = None,
    min_star: float | None = None,
    max_star: float | None = None,
    mastery: str | None = None,
    only_unmastered: bool = False,
    q: str | None = None,
    sort: str = "star",
    db: Session = Depends(_get_db),
):
    """多条件筛选并排序面试知识库列表，同时返回分类、来源与星级聚合统计。"""
    return list_knowledge_items(
        db,
        track=track,
        category=category,
        source_tag=source_tag,
        min_star=min_star,
        max_star=max_star,
        mastery=mastery,
        only_unmastered=only_unmastered,
        q=q,
        sort=sort,
    )


@interview_router.get("/knowledge/{item_id}", response_model=KnowledgeItemDetailOut)
def api_get_knowledge_detail(item_id: int, db: Session = Depends(_get_db)):
    """查询单条知识点详情及其关联的父子切片列表。"""
    return get_knowledge_detail(db, item_id)


@interview_router.post("/knowledge", response_model=KnowledgeItemDetailOut, status_code=status.HTTP_201_CREATED)
async def api_create_knowledge(
    request: Request,
    payload: KnowledgeItemCreate,
    db: Session = Depends(_get_db),
):
    """手动新建知识点并即时切分写入 FTS5 与 LanceDB 索引。"""
    return await create_knowledge_item(
        db, _get_index_manager(request), _get_embedder(request, db), payload
    )


@interview_router.patch("/knowledge/{item_id}", response_model=KnowledgeItemDetailOut)
async def api_update_knowledge(
    request: Request,
    item_id: int,
    payload: KnowledgeItemUpdate,
    db: Session = Depends(_get_db),
):
    """局部更新知识点内容、掌握度或人工星级（正文/标题变更时自动重建索引）。"""
    return await update_knowledge_item(
        db, _get_index_manager(request), _get_embedder(request, db), item_id, payload
    )


@interview_router.delete("/knowledge/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_delete_knowledge(request: Request, item_id: int, db: Session = Depends(_get_db)):
    """删除单条知识点及其关联索引。"""
    delete_knowledge_item(db, _get_index_manager(request), item_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@interview_router.post("/knowledge/batch-delete", response_model=BatchDeleteKnowledgeResult)
def api_batch_delete_knowledge(
    request: Request,
    payload: BatchDeleteKnowledgeRequest,
    db: Session = Depends(_get_db),
):
    """批量删除多条知识点及对应混合检索切片。"""
    return batch_delete_knowledge_items(db, _get_index_manager(request), payload.ids)


@interview_router.post("/knowledge/{item_id}/expand", response_model=KnowledgeItemDetailOut)
async def api_expand_knowledge(
    request: Request,
    item_id: int,
    db: Session = Depends(_get_db),
    ai_service=Depends(get_interview_ai_dep),
):
    """为指定知识点补充深度源码实践与连环追问（AI 不可用时走离线模板）并重建索引。"""
    return await expand_knowledge_item(
        db,
        ai_service,
        _get_index_manager(request),
        _get_embedder(request, db),
        item_id,
    )


@interview_router.post("/knowledge/seed-starter", response_model=SeedStarterResult)
async def api_seed_starter_knowledge(
    request: Request,
    refresh_existing: bool = False,
    db: Session = Depends(_get_db),
):
    """一键批量初始化 Top 200 高频种子题库（支持 ``refresh_existing`` 刷新已有题目）。"""
    return await seed_starter_knowledge(
        db,
        _get_index_manager(request),
        _get_embedder(request, db),
        refresh_existing=refresh_existing,
    )


@interview_router.get("/repos/presets", response_model=list[RepoPresetOut])
def api_list_repo_presets():
    """获取内置开源八股仓库预设列表。"""
    return list_repo_presets()


@interview_router.post("/repos/sync", response_model=RepoSyncResult)
async def api_sync_repo(
    request: Request,
    payload: RepoSyncRequest,
    db: Session = Depends(_get_db),
):
    """同步单个 Git 仓库或本地 Markdown 目录至知识库。"""
    return await sync_markdown_repo(
        db,
        request.app.state.settings,
        _get_index_manager(request),
        _get_embedder(request, db),
        payload,
    )


@interview_router.post("/repos/sync-all", response_model=RepoBatchSyncResult)
async def api_sync_all_repos(
    request: Request,
    max_files_per_repo: int = 1000,
    db: Session = Depends(_get_db),
):
    """顺序同步全部预设开源八股仓库。"""
    return await sync_all_preset_repos(
        db,
        request.app.state.settings,
        _get_index_manager(request),
        _get_embedder(request, db),
        max_files_per_repo=max(10, min(max_files_per_repo, 5000)),
    )


@interview_router.post("/import/nowcoder", response_model=NowcoderImportResult)
async def api_import_nowcoder(
    request: Request,
    payload: NowcoderImportRequest,
    db: Session = Depends(_get_db),
    ai_service=Depends(get_interview_ai_dep),
):
    """智能拆解牛客面经原文并执行语义去重与星级提权导入。"""
    return await import_nowcoder_experience(
        db,
        ai_service,
        _get_index_manager(request),
        _get_embedder(request, db),
        payload,
    )


@interview_router.post("/import/file", status_code=status.HTTP_201_CREATED)
async def api_import_file(
    request: Request,
    file: UploadFile = File(...),
    track: str = Form("java_backend"),
    category: str = Form(""),
    db: Session = Depends(_get_db),
):
    """上传本地 ``.md`` / ``.txt`` / ``.pdf`` 个人笔记并解析入库。"""
    raw_bytes = await file.read()
    try:
        return await import_local_document(
            db,
            _get_index_manager(request),
            _get_embedder(request, db),
            filename=file.filename or "note.md",
            content_bytes=raw_bytes,
            track=track,
            category=category,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@interview_router.get("/rag/status", response_model=RagStatusOut)
def api_rag_status(request: Request, db: Session = Depends(_get_db)):
    """返回当前向量引擎、Cross-Encoder 精排引擎状态及已建索引切片总数。"""
    embedder = _get_embedder(request, db)
    reranker = _get_reranker(request)
    emb_info = embedder.describe()
    rr_info = (
        reranker.describe()
        if reranker is not None
        else {"enabled": False, "engine": "disabled", "model": "none"}
    )
    chunk_count = int(db.query(func.count(KnowledgeChunk.id)).scalar() or 0)
    return RagStatusOut(
        embedding_engine=str(emb_info["engine"]),
        embedding_model=str(emb_info["model"]),
        embedding_dim=int(emb_info["dim"]),
        rerank_enabled=bool(rr_info["enabled"]),
        rerank_engine=str(rr_info["engine"]),
        rerank_model=str(rr_info["model"]),
        chunk_count=chunk_count,
    )


@interview_router.post("/rag/search", response_model=list[RagChunkHit])
async def api_rag_search(
    request: Request,
    payload: RagSearchRequest,
    db: Session = Depends(_get_db),
):
    """执行两阶段混合检索（LanceDB + FTS5 + RRF -> ``to_thread`` Cross-Encoder 精排）并返回命中切片。"""
    embedder = _get_embedder(request, db)
    reranker = _get_reranker(request)
    query_vec = await embedder.embed_query(payload.query)
    # 若启用了精排器，第一阶段将粗召回候选池放大到至少 15 条（或 top_k * 3）
    cand_k = max(15, payload.top_k * 3) if reranker is not None else payload.top_k
    hits = _get_index_manager(request).hybrid_search(
        db, payload.query, query_vec, track=payload.track, top_k=cand_k
    )
    if reranker is not None and hits:
        # 交叉编码器推理放到工作线程中运行，防止阻塞 FastAPI 异步主循环
        hits = await asyncio.to_thread(reranker.rerank_hits_sync, payload.query, hits, top_k=payload.top_k)
    return hits


@interview_router.post("/rag/chat")
async def api_rag_chat(
    request: Request,
    payload: RagChatRequest,
    db: Session = Depends(_get_db),
    ai_service=Depends(get_interview_ai_dep),
):
    """流式 RAG 技术私教问答接口（SSE：先发 ``citations``，后发答案增量，支持离线降级）。"""
    return StreamingResponse(
        stream_rag_chat_sse(
            db,
            ai_service,
            _get_index_manager(request),
            _get_embedder(request, db),
            payload,
            reranker=_get_reranker(request),
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@interview_router.get("/wrong-questions", response_model=list[WrongQuestionOut])
def api_list_wrong_questions(
    resolved: bool | None = None,
    track: str | None = None,
    db: Session = Depends(_get_db),
):
    """查询错题本列表（支持按是否已解决与赛道过滤）。"""
    return list_wrong_questions(db, resolved=resolved, track=track)


@interview_router.post("/wrong-questions", response_model=WrongQuestionOut, status_code=status.HTTP_201_CREATED)
def api_create_wrong_question(payload: WrongQuestionCreate, db: Session = Depends(_get_db)):
    """手动新增一条错题记录。"""
    return create_wrong_question(db, payload)


@interview_router.patch("/wrong-questions/{wrong_id}", response_model=WrongQuestionOut)
def api_update_wrong_question(
    wrong_id: int, payload: WrongQuestionUpdate, db: Session = Depends(_get_db)
):
    """更新错题解决状态、薄弱点说明、参考答案或复习次数。"""
    return update_wrong_question(db, wrong_id, payload)


@interview_router.delete("/wrong-questions/{wrong_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_delete_wrong_question(wrong_id: int, db: Session = Depends(_get_db)):
    """删除指定错题记录。"""
    delete_wrong_question(db, wrong_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@interview_router.get("/sessions", response_model=list[MockSessionSummaryOut])
def api_list_sessions(limit: int = 30, db: Session = Depends(_get_db)):
    """查询历史模拟面试会话摘要列表。"""
    return list_mock_sessions(db, limit=limit)


@interview_router.post("/sessions", response_model=MockSessionOut, status_code=status.HTTP_201_CREATED)
async def api_create_session(
    payload: MockSessionCreate,
    db: Session = Depends(_get_db),
    ai_service=Depends(get_interview_ai_dep),
):
    """发起新的模拟面试会话并生成开场提问。"""
    return await create_mock_session(db, ai_service, payload)


@interview_router.get("/sessions/{session_id}", response_model=MockSessionOut)
def api_get_session(session_id: int, db: Session = Depends(_get_db)):
    """获取指定模拟面试会话完整记录、五维评分及关联错题。"""
    return get_mock_session(db, session_id)


@interview_router.post("/sessions/{session_id}/turn")
async def api_session_turn(
    request: Request,
    session_id: int,
    payload: MockSessionTurnRequest,
    db: Session = Depends(_get_db),
    ai_service=Depends(get_interview_ai_dep),
):
    """提交模拟面试单轮作答、切阶段或求助提示，以 SSE 流式返回评估与下一轮追问。"""
    return StreamingResponse(
        stream_mock_turn_sse(
            db,
            ai_service,
            _get_index_manager(request),
            _get_embedder(request, db),
            session_id,
            payload,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@interview_router.post("/sessions/{session_id}/finish", response_model=MockSessionOut)
async def api_finish_session(
    request: Request,
    session_id: int,
    db: Session = Depends(_get_db),
    ai_service=Depends(get_interview_ai_dep),
):
    """手动结束模拟面试会话，统一完成全部未评分轮次打分/错题沉淀并持久化最终复盘报告。"""
    return await finish_mock_session(
        db,
        ai_service,
        session_id,
        index_manager=_get_index_manager(request),
        embedder=_get_embedder(request, db),
    )


@interview_router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_delete_session(session_id: int, db: Session = Depends(_get_db)):
    """删除指定模拟面试会话记录。"""
    delete_mock_session(db, session_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@interview_router.get("/voice/status")
def api_voice_status(request: Request, db: Session = Depends(_get_db)):
    """返回当前 STT/TTS 配置及本地 SenseVoice 依赖与模型文件就绪状态，并按需触发后台预热。"""
    models_dir = request.app.state.settings.models_dir
    warmup_sensevoice_background(models_dir)
    return get_voice_runtime_status(db, models_dir)


@interview_router.post("/voice/tts")
async def api_voice_tts(
    request: Request,
    payload: VoiceTtsRequest,
    db: Session = Depends(_get_db),
):
    """将面试官文字合成为语音流（默认本地离线 Kokoro WAV，或 Edge-TTS/OpenAI TTS MP3）返回给前端播放。"""
    try:
        audio_bytes, media_type = await synthesize_tts_audio(
            db,
            request.app.state.secret_box,
            payload.text,
            voice_override=payload.voice,
            models_dir=request.app.state.settings.models_dir,
        )
        return Response(content=audio_bytes, media_type=media_type, headers={"Cache-Control": "no-store"})
    except VoiceServiceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@interview_router.post("/voice/stt")
async def api_voice_stt(
    request: Request,
    file: UploadFile = File(...),
    prompt_hint: str = Form(""),
    db: Session = Depends(_get_db),
):
    """接收候选人语音录音并转写为中英混合文本（默认本地 Faster-Whisper 热词，可选 SenseVoice / Whisper API）。"""
    raw_bytes = await file.read()
    try:
        text_out = await transcribe_stt_audio(
            db,
            request.app.state.secret_box,
            filename=file.filename or "speech.wav",
            content_bytes=raw_bytes,
            content_type=file.content_type,
            models_dir=request.app.state.settings.models_dir,
            prompt_hint=prompt_hint,
        )
        return {"text": text_out}
    except VoiceServiceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
