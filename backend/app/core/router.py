from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.ai_service import (
    build_ai_service,
    build_ephemeral_ai_service,
    get_or_create_ai_config,
    normalize_base_url,
)
from app.core.crypto import mask_api_key
from app.core.health_service import check_system_health, create_data_backup_zip
from app.core.job_service import (
    build_dashboard_summary,
    delete_job_posting,
    list_job_postings,
    to_job_out,
    upsert_job_posting,
)
from app.core.models import AIProviderConfig
from app.core.schemas import (
    AIConfigOut,
    AIConfigUpdate,
    AIModelsOut,
    AIModelsRequest,
    AITestRequest,
    AITestResult,
    DashboardSummaryOut,
    JobPostingCreate,
    JobPostingOut,
    SystemHealthOut,
)


def _get_db(request: Request):
    session_local = request.app.state.session_local
    db = session_local()
    try:
        yield db
    finally:
        db.close()


router = APIRouter(prefix="/api/core", tags=["core"])


def _to_ai_config_out(cfg: AIProviderConfig, secret_box) -> AIConfigOut:
    raw_key = secret_box.safe_decrypt(cfg.api_key_encrypted)
    raw_emb_key = secret_box.safe_decrypt(cfg.embedding_api_key_encrypted)
    return AIConfigOut(
        preset_name=cfg.preset_name,
        base_url=cfg.base_url,
        has_api_key=bool(raw_key),
        api_key_masked=mask_api_key(raw_key),
        primary_model=cfg.primary_model,
        fast_model=cfg.fast_model,
        embedding_mode=cfg.embedding_mode,
        embedding_model=cfg.embedding_model,
        embedding_base_url=cfg.embedding_base_url,
        has_embedding_api_key=bool(raw_emb_key),
        stt_provider=cfg.stt_provider,
        tts_provider=cfg.tts_provider,
        tts_voice=cfg.tts_voice,
    )


@router.get("/ai-config", response_model=AIConfigOut)
def get_ai_config(request: Request, db: Session = Depends(_get_db)):
    cfg = get_or_create_ai_config(db)
    return _to_ai_config_out(cfg, request.app.state.secret_box)


@router.put("/ai-config", response_model=AIConfigOut)
def update_ai_config(payload: AIConfigUpdate, request: Request, db: Session = Depends(_get_db)):
    cfg = get_or_create_ai_config(db)
    secret_box = request.app.state.secret_box
    cfg.preset_name = payload.preset_name
    cfg.base_url = normalize_base_url(payload.base_url)
    if payload.api_key is not None and payload.api_key.strip() != "":
        cfg.api_key_encrypted = secret_box.encrypt(payload.api_key.strip())
    cfg.primary_model = payload.primary_model
    cfg.fast_model = payload.fast_model
    cfg.embedding_mode = payload.embedding_mode
    cfg.embedding_model = payload.embedding_model
    cfg.embedding_base_url = payload.embedding_base_url
    if payload.embedding_api_key is not None and payload.embedding_api_key.strip() != "":
        cfg.embedding_api_key_encrypted = secret_box.encrypt(payload.embedding_api_key.strip())
    cfg.stt_provider = payload.stt_provider
    cfg.tts_provider = payload.tts_provider
    cfg.tts_voice = payload.tts_voice
    db.commit()
    db.refresh(cfg)
    return _to_ai_config_out(cfg, secret_box)


@router.post("/ai-config/test", response_model=AITestResult)
async def test_ai_config(
    request: Request,
    payload: AITestRequest | None = Body(default=None),
    db: Session = Depends(_get_db),
):
    has_override = payload is not None and any(
        (val or "").strip()
        for val in (
            payload.base_url,
            payload.api_key,
            payload.primary_model,
            payload.fast_model,
        )
    )
    if has_override and payload is not None:
        service = build_ephemeral_ai_service(
            db,
            request.app.state.secret_box,
            base_url=payload.base_url,
            api_key=payload.api_key,
            primary_model=payload.primary_model,
            fast_model=payload.fast_model,
        )
    else:
        service = build_ai_service(db, request.app.state.secret_box)
    ok, latency_ms, model, message = await service.test_connection()
    return AITestResult(ok=ok, latency_ms=latency_ms, model=model, message=message)


@router.post("/ai-config/models", response_model=AIModelsOut)
async def list_ai_models(
    request: Request,
    payload: AIModelsRequest | None = Body(default=None),
    db: Session = Depends(_get_db),
):
    service = build_ephemeral_ai_service(
        db,
        request.app.state.secret_box,
        base_url=payload.base_url if payload else None,
        api_key=payload.api_key if payload else None,
    )
    ok, models, message = await service.list_models()
    return AIModelsOut(ok=ok, models=models, message=message)


@router.get("/health", response_model=SystemHealthOut)
def get_health(request: Request, db: Session = Depends(_get_db)):
    return check_system_health(db, request.app.state.settings)


@router.post("/backup")
def download_backup(request: Request):
    zip_path = create_data_backup_zip(request.app.state.settings)
    return FileResponse(path=zip_path, media_type="application/zip", filename=zip_path.name)


@router.get("/jobs", response_model=list[JobPostingOut])
def api_list_jobs(track: str | None = None, db: Session = Depends(_get_db)):
    return [to_job_out(j) for j in list_job_postings(db, track=track)]


@router.post("/jobs", response_model=JobPostingOut, status_code=status.HTTP_201_CREATED)
def api_upsert_job(payload: JobPostingCreate, db: Session = Depends(_get_db)):
    return to_job_out(upsert_job_posting(db, payload))


@router.delete("/jobs/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_delete_job(job_id: int, db: Session = Depends(_get_db)):
    if not delete_job_posting(db, job_id):
        raise HTTPException(status_code=404, detail="JD 不存在")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/dashboard/summary", response_model=DashboardSummaryOut)
def api_dashboard_summary(db: Session = Depends(_get_db)):
    return build_dashboard_summary(db)
