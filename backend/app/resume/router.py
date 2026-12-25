"""简历工作台 FastAPI 路由层（前缀 `/api/resume`）。

提供简历上传与解析、版本 CRUD 与 Fork、单块/框选区域编辑、历史快照恢复与一步撤销、
原样式页面图像（擦除底图/原图/矢量合成预览图）访问、AI Agent 流式精修以及 PDF/PNG 导出下载接口。
"""

from pathlib import Path
from typing import Literal
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Session

from app.core.ai_service import build_ai_service
from app.core.models import JobPosting, ResumeVersion
from app.resume.agent import stream_resume_agent_sse
from app.resume.exporter import export_resume_version
from app.resume.extractor import render_original_pdf_page_image
from app.resume.schemas import (
    ResumeAgentChatRequest,
    ResumeBlockUpdate,
    ResumeExportOut,
    ResumeExportRequest,
    ResumeForkRequest,
    ResumeRegionUpdate,
    ResumeSnapshotOut,
    ResumeVersionMetaUpdate,
    ResumeVersionOut,
)
from app.resume.service import (
    _load_structured,
    delete_resume_version,
    fork_resume_version,
    get_resume_version,
    list_resume_snapshots,
    list_resume_versions,
    render_version_pdf_page,
    reparse_resume_version,
    restore_resume_snapshot,
    revert_original_block,
    undo_resume_version,
    update_resume_block,
    update_resume_blocks,
    update_resume_version_meta,
    upload_and_parse_resume,
)

router = APIRouter(prefix="/api/resume", tags=["resume"])


def _get_db(request: Request):
    """从应用全局状态获取数据库 Session 并在请求结束时关闭。"""
    session_local = request.app.state.session_local
    db = session_local()
    try:
        yield db
    finally:
        db.close()


def get_ai_service_dep(request: Request, db: Session = Depends(_get_db)):
    """构建绑定当前数据库配置与密钥解密盒的 AIService 依赖。"""
    return build_ai_service(db, request.app.state.secret_box)


@router.post("/upload", response_model=ResumeVersionOut, status_code=status.HTTP_201_CREATED)
async def api_upload_resume(
    request: Request,
    file: UploadFile = File(...),
    track: str = Form("java_backend"),
    db: Session = Depends(_get_db),
    ai_service=Depends(get_ai_service_dep),
):
    """上传 PDF/DOCX 简历文件，完成版面提取与 AI 结构化解析并生成初始 v1 版本。"""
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
    """列出所有简历版本（按最近更新时间倒序）。"""
    return list_resume_versions(db)


@router.get("/versions/{version_id}", response_model=ResumeVersionOut)
def api_get_version(version_id: int, db: Session = Depends(_get_db)):
    """获取指定简历版本详情及 JD 缺口分析。"""
    return get_resume_version(db, version_id)


@router.post("/versions/{version_id}/fork", response_model=ResumeVersionOut, status_code=status.HTTP_201_CREATED)
def api_fork_version(version_id: int, payload: ResumeForkRequest, db: Session = Depends(_get_db)):
    """基于现有版本分叉出一个新的独立版本（如面向不同岗位投递的定制版）。"""
    return fork_resume_version(db, version_id, payload)


@router.patch("/versions/{version_id}", response_model=ResumeVersionOut)
def api_update_version_meta(
    version_id: int, payload: ResumeVersionMetaUpdate, db: Session = Depends(_get_db)
):
    """更新版本元信息（名称、模板、渲染模式、关联 JD）。"""
    return update_resume_version_meta(db, version_id, payload)


@router.delete("/versions/{version_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_delete_version(
    version_id: int, request: Request, db: Session = Depends(_get_db)
):
    """删除简历版本并清理关联导出产物与孤儿上传目录。"""
    delete_resume_version(db, request.app.state.settings, version_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/versions/{version_id}/block", response_model=ResumeVersionOut)
def api_update_block(
    version_id: int, payload: ResumeBlockUpdate, db: Session = Depends(_get_db)
):
    """更新单个文本块内容或字号/加粗样式（支持模板与原样式双模式）。"""
    return update_resume_block(db, version_id, payload)


@router.patch("/versions/{version_id}/blocks", response_model=ResumeVersionOut)
def api_update_blocks(
    version_id: int, payload: ResumeRegionUpdate, db: Session = Depends(_get_db)
):
    """原子更新单块或框选的多块区域（PDF 下合并多块、DOCX/模板下按行分配）。"""
    return update_resume_blocks(db, version_id, payload)


@router.post("/versions/{version_id}/reparse", response_model=ResumeVersionOut)
async def api_reparse_version(
    version_id: int,
    request: Request,
    db: Session = Depends(_get_db),
    ai_service=Depends(get_ai_service_dep),
):
    """使用当前 AI 配置重新提取并解析源简历文档，解析前自动创建备份快照。"""
    return await reparse_resume_version(
        db=db,
        settings=request.app.state.settings,
        ai_service=ai_service,
        version_id=version_id,
    )


@router.get("/versions/{version_id}/snapshots", response_model=list[ResumeSnapshotOut])
def api_list_snapshots(version_id: int, db: Session = Depends(_get_db)):
    """获取该版本下的历史快照列表（最新在前）。"""
    return list_resume_snapshots(db, version_id)


@router.post("/versions/{version_id}/snapshots/{snapshot_id}/restore", response_model=ResumeVersionOut)
def api_restore_snapshot(version_id: int, snapshot_id: int, db: Session = Depends(_get_db)):
    """将版本回滚到指定的历史快照状态。"""
    return restore_resume_snapshot(db, version_id, snapshot_id)


@router.post("/versions/{version_id}/undo", response_model=ResumeVersionOut)
def api_undo_version(version_id: int, db: Session = Depends(_get_db)):
    """弹出最近一次快照实现“一步撤回”。"""
    return undo_resume_version(db, version_id)


@router.post("/versions/{version_id}/blocks/{block_id}/revert", response_model=ResumeVersionOut)
def api_revert_block(version_id: int, block_id: str, db: Session = Depends(_get_db)):
    """将单个原样式块（含框选合并的子块）精准还原为上传时的原始文本与像素状态。"""
    return revert_original_block(db, version_id, block_id)


@router.get("/versions/{version_id}/page-bg/{page_index}")
def api_get_pdf_page_bg(version_id: int, page_index: int, request: Request, db: Session = Depends(_get_db)):
    """返回擦除所有文本后的干净 PDF 页面底图 PNG（供前端 Canvas 遮罩使用）。"""
    if page_index < 0:
        raise HTTPException(status_code=400, detail="无效的页面索引")
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")
    pages_dir = (request.app.state.settings.uploads_dir / f"resume_{version.resume_id}" / "pages").resolve()
    bg_path = (pages_dir / f"page_{page_index}.png").resolve()
    # 使用 is_relative_to 防御路径穿越攻击
    if not bg_path.is_relative_to(pages_dir) or not bg_path.exists():
        raise HTTPException(status_code=404, detail="页面底图不存在")
    return FileResponse(bg_path, media_type="image/png")


@router.get("/versions/{version_id}/rendered-page/{page_index}")
def api_get_pdf_rendered_page(
    version_id: int, page_index: int, request: Request, db: Session = Depends(_get_db)
):
    """返回经过 PyMuPDF 局部矢量合成后的当前页面预览 PNG（禁浏览器缓存以确保实时性）。"""
    rendered_path = render_version_pdf_page(
        db, request.app.state.settings, version_id, page_index
    )
    return FileResponse(
        rendered_path,
        media_type="image/png",
        headers={"Cache-Control": "no-cache"},
    )


@router.get("/versions/{version_id}/orig-page/{page_index}")
def api_get_pdf_orig_page(version_id: int, page_index: int, request: Request, db: Session = Depends(_get_db)):
    """返回未做任何擦除的 100% 原版 PDF 页面图像（若历史数据缺失则按需补渲染）。"""
    if page_index < 0:
        raise HTTPException(status_code=400, detail="无效的页面索引")
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")
    resume_dir = (request.app.state.settings.uploads_dir / f"resume_{version.resume_id}").resolve()
    pages_dir = (resume_dir / "pages").resolve()
    orig_path = (pages_dir / f"orig_page_{page_index}.png").resolve()
    if not orig_path.is_relative_to(pages_dir):
        raise HTTPException(status_code=404, detail="原始页面图像不存在")
    if not orig_path.exists():
        # 兼容老版本未生成 orig_page_X.png 的记录，现场从源 PDF 按需补渲染
        src_str = version.resume.source_file_path if version.resume else ""
        src_pdf = Path(src_str) if src_str else (resume_dir / "source.pdf")
        if src_pdf.suffix.lower() == ".pdf" and src_pdf.exists():
            render_original_pdf_page_image(src_pdf, page_index, orig_path)
    if not orig_path.exists():
        raise HTTPException(status_code=404, detail="原始页面图像不存在")
    return FileResponse(orig_path, media_type="image/png")


@router.post("/versions/{version_id}/agent/chat")
async def api_agent_chat(
    version_id: int,
    payload: ResumeAgentChatRequest,
    db: Session = Depends(_get_db),
    ai_service=Depends(get_ai_service_dep),
):
    """面向选中简历块的 SSE 流式精修对话接口，自动注入整份简历摘要与绑定岗位 JD。"""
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
    """触发导出当前版本为 A4 PDF 或高清 PNG，返回下载路径与实际渲染引擎信息。"""
    return await export_resume_version(
        db=db, settings=request.app.state.settings, version_id=version_id, fmt=payload.format
    )


@router.get("/versions/{version_id}/download/{fmt}")
def api_download_export(
    version_id: int,
    fmt: Literal["pdf", "png"],
    db: Session = Depends(_get_db),
):
    """下载已导出的 PDF 或 PNG 简历文件。"""
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")
    path_str = version.exported_pdf_path if fmt == "pdf" else version.exported_image_path
    if not path_str or not Path(path_str).exists():
        raise HTTPException(status_code=404, detail="尚未导出对应文件")
    media = "application/pdf" if fmt == "pdf" else "image/png"
    return FileResponse(path_str, media_type=media, filename=f"{version.version_name}.{fmt}")
