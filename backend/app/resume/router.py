from pathlib import Path
from typing import Literal
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Session

from app.core.ai_service import build_ai_service
from app.core.models import JobPosting, ResumeVersion
from app.resume.agent import stream_resume_agent_sse
from app.resume.exporter import export_resume_version
from app.resume.schemas import (
    ResumeAgentChatRequest,
    ResumeBlockUpdate,
    ResumeExportOut,
    ResumeExportRequest,
    ResumeForkRequest,
    ResumeSnapshotOut,
    ResumeVersionMetaUpdate,
    ResumeVersionOut,
)
from app.resume.service import (
    _load_structured,
    fork_resume_version,
    get_resume_version,
    list_resume_snapshots,
    list_resume_versions,
    restore_resume_snapshot,
    update_resume_block,
    update_resume_version_meta,
    upload_and_parse_resume,
)

router = APIRouter(prefix="/api/resume", tags=["resume"])


def _get_db(request: Request):
    session_local = request.app.state.session_local
    db = session_local()
    try:
        yield db
    finally:
        db.close()


def get_ai_service_dep(request: Request, db: Session = Depends(_get_db)):
    return build_ai_service(db, request.app.state.secret_box)


@router.post("/upload", response_model=ResumeVersionOut, status_code=status.HTTP_201_CREATED)
async def api_upload_resume(
    request: Request,
    file: UploadFile = File(...),
    track: str = Form("java_backend"),
    db: Session = Depends(_get_db),
    ai_service=Depends(get_ai_service_dep),
):
    content = await file.read()
    return await upload_and_parse_resume(
        db=db,
        settings=request.app.state.settings,
        ai_service=ai_service,
        filename=file.filename or "resume.pdf",
        content=content,
        track=track,
    )


@router.get("/versions", response_model=list[ResumeVersionOut])
def api_list_versions(db: Session = Depends(_get_db)):
    return list_resume_versions(db)


@router.get("/versions/{version_id}", response_model=ResumeVersionOut)
def api_get_version(version_id: int, db: Session = Depends(_get_db)):
    return get_resume_version(db, version_id)


@router.post("/versions/{version_id}/fork", response_model=ResumeVersionOut, status_code=status.HTTP_201_CREATED)
def api_fork_version(version_id: int, payload: ResumeForkRequest, db: Session = Depends(_get_db)):
    return fork_resume_version(db, version_id, payload)


@router.patch("/versions/{version_id}", response_model=ResumeVersionOut)
def api_update_version_meta(
    version_id: int, payload: ResumeVersionMetaUpdate, db: Session = Depends(_get_db)
):
    return update_resume_version_meta(db, version_id, payload)


@router.patch("/versions/{version_id}/block", response_model=ResumeVersionOut)
def api_update_block(
    version_id: int, payload: ResumeBlockUpdate, db: Session = Depends(_get_db)
):
    return update_resume_block(db, version_id, payload)


@router.get("/versions/{version_id}/snapshots", response_model=list[ResumeSnapshotOut])
def api_list_snapshots(version_id: int, db: Session = Depends(_get_db)):
    return list_resume_snapshots(db, version_id)


@router.post("/versions/{version_id}/snapshots/{snapshot_id}/restore", response_model=ResumeVersionOut)
def api_restore_snapshot(version_id: int, snapshot_id: int, db: Session = Depends(_get_db)):
    return restore_resume_snapshot(db, version_id, snapshot_id)


@router.get("/versions/{version_id}/page-bg/{page_index}")
def api_get_pdf_page_bg(version_id: int, page_index: int, request: Request, db: Session = Depends(_get_db)):
    if page_index < 0:
        raise HTTPException(status_code=400, detail="无效的页面索引")
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")
    pages_dir = (request.app.state.settings.uploads_dir / f"resume_{version.resume_id}" / "pages").resolve()
    bg_path = (pages_dir / f"page_{page_index}.png").resolve()
    if not bg_path.is_relative_to(pages_dir) or not bg_path.exists():
        raise HTTPException(status_code=404, detail="页面底图不存在")
    return FileResponse(bg_path, media_type="image/png")


@router.post("/versions/{version_id}/agent/chat")
async def api_agent_chat(
    version_id: int,
    payload: ResumeAgentChatRequest,
    db: Session = Depends(_get_db),
    ai_service=Depends(get_ai_service_dep),
):
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")
    structured = _load_structured(version)
    jd_id = payload.job_posting_id or version.bound_job_id
    jd_text = None
    if jd_id:
        job = db.get(JobPosting, jd_id)
        if job is not None:
            jd_text = job.jd_text

    return StreamingResponse(
        stream_resume_agent_sse(
            ai_service=ai_service, req=payload, structured=structured, jd_text=jd_text
        ),
        media_type="text/event-stream",
    )


@router.post("/versions/{version_id}/export", response_model=ResumeExportOut)
async def api_export_resume(
    version_id: int,
    payload: ResumeExportRequest,
    request: Request,
    db: Session = Depends(_get_db),
):
    return await export_resume_version(
        db=db, settings=request.app.state.settings, version_id=version_id, fmt=payload.format
    )


@router.get("/versions/{version_id}/download/{fmt}")
def api_download_export(
    version_id: int,
    fmt: Literal["pdf", "png"],
    db: Session = Depends(_get_db),
):
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")
    path_str = version.exported_pdf_path if fmt == "pdf" else version.exported_image_path
    if not path_str or not Path(path_str).exists():
        raise HTTPException(status_code=404, detail="尚未导出对应文件")
    media = "application/pdf" if fmt == "pdf" else "image/png"
    return FileResponse(path_str, media_type=media, filename=f"{version.version_name}.{fmt}")
