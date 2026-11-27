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
    synthesize_tts_audio,
    transcribe_stt_audio,
)


def _get_db(request: Request):
    session_local = request.app.state.session_local
    db = session_local()
    try:
        yield db
    finally:
        db.close()


def _get_index_manager(request: Request) -> HybridIndexManager:
    return request.app.state.hybrid_index


def _get_embedder(request: Request, db: Session) -> EmbeddingService:
    cfg = get_or_create_ai_config(db)
    return EmbeddingService.from_ai_config(
        cfg,
        request.app.state.secret_box,
        models_dir=request.app.state.settings.models_dir,
    )


def _get_reranker(request: Request):
    return getattr(request.app.state, "reranker", None)


def get_interview_ai_dep(request: Request, db: Session = Depends(_get_db)):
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
    return get_knowledge_detail(db, item_id)


@interview_router.post("/knowledge", response_model=KnowledgeItemDetailOut, status_code=status.HTTP_201_CREATED)
async def api_create_knowledge(
    request: Request,
    payload: KnowledgeItemCreate,
    db: Session = Depends(_get_db),
):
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
    return await update_knowledge_item(
        db, _get_index_manager(request), _get_embedder(request, db), item_id, payload
    )


@interview_router.delete("/knowledge/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_delete_knowledge(request: Request, item_id: int, db: Session = Depends(_get_db)):
    delete_knowledge_item(db, _get_index_manager(request), item_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@interview_router.post("/knowledge/batch-delete", response_model=BatchDeleteKnowledgeResult)
def api_batch_delete_knowledge(
    request: Request,
    payload: BatchDeleteKnowledgeRequest,
    db: Session = Depends(_get_db),
):
    return batch_delete_knowledge_items(db, _get_index_manager(request), payload.ids)


@interview_router.post("/knowledge/{item_id}/expand", response_model=KnowledgeItemDetailOut)
async def api_expand_knowledge(
    request: Request,
    item_id: int,
    db: Session = Depends(_get_db),
    ai_service=Depends(get_interview_ai_dep),
):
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
    return await seed_starter_knowledge(
        db,
        _get_index_manager(request),
        _get_embedder(request, db),
        refresh_existing=refresh_existing,
    )


@interview_router.get("/repos/presets", response_model=list[RepoPresetOut])
def api_list_repo_presets():
    return list_repo_presets()


@interview_router.post("/repos/sync", response_model=RepoSyncResult)
async def api_sync_repo(
    request: Request,
    payload: RepoSyncRequest,
    db: Session = Depends(_get_db),
):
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
    embedder = _get_embedder(request, db)
    reranker = _get_reranker(request)
    query_vec = await embedder.embed_query(payload.query)
    cand_k = max(15, payload.top_k * 3) if reranker is not None else payload.top_k
    hits = _get_index_manager(request).hybrid_search(
        db, payload.query, query_vec, track=payload.track, top_k=cand_k
    )
    if reranker is not None and hits:
        hits = await asyncio.to_thread(reranker.rerank_hits_sync, payload.query, hits, top_k=payload.top_k)
    return hits


@interview_router.post("/rag/chat")
async def api_rag_chat(
    request: Request,
    payload: RagChatRequest,
    db: Session = Depends(_get_db),
    ai_service=Depends(get_interview_ai_dep),
):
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
    return list_wrong_questions(db, resolved=resolved, track=track)


@interview_router.post("/wrong-questions", response_model=WrongQuestionOut, status_code=status.HTTP_201_CREATED)
def api_create_wrong_question(payload: WrongQuestionCreate, db: Session = Depends(_get_db)):
    return create_wrong_question(db, payload)


@interview_router.patch("/wrong-questions/{wrong_id}", response_model=WrongQuestionOut)
def api_update_wrong_question(
    wrong_id: int, payload: WrongQuestionUpdate, db: Session = Depends(_get_db)
):
    return update_wrong_question(db, wrong_id, payload)


@interview_router.delete("/wrong-questions/{wrong_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_delete_wrong_question(wrong_id: int, db: Session = Depends(_get_db)):
    delete_wrong_question(db, wrong_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@interview_router.get("/sessions", response_model=list[MockSessionSummaryOut])
def api_list_sessions(limit: int = 30, db: Session = Depends(_get_db)):
    return list_mock_sessions(db, limit=limit)


@interview_router.post("/sessions", response_model=MockSessionOut, status_code=status.HTTP_201_CREATED)
async def api_create_session(
    payload: MockSessionCreate,
    db: Session = Depends(_get_db),
    ai_service=Depends(get_interview_ai_dep),
):
    return await create_mock_session(db, ai_service, payload)


@interview_router.get("/sessions/{session_id}", response_model=MockSessionOut)
def api_get_session(session_id: int, db: Session = Depends(_get_db)):
    return get_mock_session(db, session_id)


@interview_router.post("/sessions/{session_id}/turn")
async def api_session_turn(
    request: Request,
    session_id: int,
    payload: MockSessionTurnRequest,
    db: Session = Depends(_get_db),
    ai_service=Depends(get_interview_ai_dep),
):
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
    session_id: int,
    db: Session = Depends(_get_db),
    ai_service=Depends(get_interview_ai_dep),
):
    return await finish_mock_session(db, ai_service, session_id)


@interview_router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_delete_session(session_id: int, db: Session = Depends(_get_db)):
    delete_mock_session(db, session_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@interview_router.post("/voice/tts")
async def api_voice_tts(
    request: Request,
    payload: VoiceTtsRequest,
    db: Session = Depends(_get_db),
):
    try:
        audio_bytes, media_type = await synthesize_tts_audio(
            db, request.app.state.secret_box, payload.text, voice_override=payload.voice
        )
        return Response(content=audio_bytes, media_type=media_type, headers={"Cache-Control": "no-store"})
    except VoiceServiceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@interview_router.post("/voice/stt")
async def api_voice_stt(
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(_get_db),
):
    raw_bytes = await file.read()
    try:
        text_out = await transcribe_stt_audio(
            db,
            request.app.state.secret_box,
            filename=file.filename or "speech.webm",
            content_bytes=raw_bytes,
            content_type=file.content_type,
        )
        return {"text": text_out}
    except VoiceServiceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
