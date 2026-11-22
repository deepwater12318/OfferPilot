from pathlib import Path
import json
import shutil
from uuid import uuid4
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.models import JobPosting, Resume, ResumeSnapshot, ResumeVersion
from app.resume.docx_writer import write_docx_block_updates
from app.resume.extractor import extract_docx_document, extract_pdf_document
from app.resume.parser import parse_resume_to_structured_with_status
from app.resume.schemas import (
    OriginalLayoutDocument,
    ResumeBlockUpdate,
    ResumeForkRequest,
    ResumeRegionUpdate,
    ResumeSnapshotOut,
    ResumeStructuredData,
    ResumeVersionMetaUpdate,
    ResumeVersionOut,
)

TECH_KEYWORDS = [
    "Java", "JVM", "Spring Boot", "Spring Cloud", "MySQL", "Redis", "Kafka", "RocketMQ",
    "RabbitMQ", "Netty", "Dubbo", "Elasticsearch", "Docker", "Kubernetes", "K8s", "Linux",
    "Python", "FastAPI", "RAG", "Agent", "LangChain", "LangGraph", "MCP", "LLM", "Prompt",
    "Milvus", "LanceDB", "Vector", "Embedding", "Rerank", "PyTorch", "vLLM", "高并发", "分布式事务",
]


def compute_missing_keywords(structured: ResumeStructuredData, jd_text: str | None) -> list[str]:
    """Return keywords present in jd_text that do not appear in the structured resume."""
    if not jd_text:
        return []
    resume_blob = structured.model_dump_json().lower()
    jd_lower = jd_text.lower()
    missing: list[str] = []
    for kw in TECH_KEYWORDS:
        if kw.lower() in jd_lower and kw.lower() not in resume_blob:
            missing.append(kw)
    return missing


def _load_structured(version: ResumeVersion) -> ResumeStructuredData:
    raw = json.loads(version.structured_json or "{}")
    return ResumeStructuredData.model_validate(raw) if raw else ResumeStructuredData()


def _load_original(version: ResumeVersion) -> OriginalLayoutDocument | None:
    raw = json.loads(version.original_layout_json or "{}")
    if not raw or "source_type" not in raw:
        return None
    return OriginalLayoutDocument.model_validate(raw)


def _sync_working_docx(version: ResumeVersion, orig: OriginalLayoutDocument | None) -> None:
    """Write all original-layout block texts back to the version's working .docx file."""
    if orig is None or orig.source_type != "docx" or not version.resume.source_file_path:
        return
    src_path = Path(version.resume.source_file_path)
    if not src_path.exists():
        return
    working_path = src_path.parent / f"version_{version.id}.docx"
    updates = {b.block_id: b.text for p in orig.pages for b in p.blocks}
    write_docx_block_updates(src_path, working_path, updates)
    version.working_docx_path = str(working_path)


def to_version_out(db: Session, version: ResumeVersion, *, parse_warning: str = "") -> ResumeVersionOut:
    """Convert an ORM ResumeVersion into the API response schema with JD gap analysis."""
    structured = _load_structured(version)
    original = _load_original(version)
    jd_text = None
    if version.bound_job_id:
        job = db.get(JobPosting, version.bound_job_id)
        if job is not None:
            jd_text = job.jd_text
    missing = compute_missing_keywords(structured, jd_text)
    return ResumeVersionOut(
        id=version.id,
        resume_id=version.resume_id,
        title=version.resume.title,
        track=version.resume.track,
        source_file_type=version.resume.source_file_type,
        version_name=version.version_name,
        render_mode=version.render_mode,  # type: ignore[arg-type]
        template_id=version.template_id,
        bound_job_id=version.bound_job_id,
        structured_data=structured,
        original_layout=original,
        missing_keywords=missing,
        exported_pdf_url=f"/api/resume/versions/{version.id}/download/pdf" if version.exported_pdf_path else None,
        exported_image_url=f"/api/resume/versions/{version.id}/download/png" if version.exported_image_path else None,
        updated_at=version.updated_at,
        parse_warning=parse_warning,
    )


def _extract_document(
    staged_path: Path, ext: str, staging_dir: Path
) -> tuple[str, OriginalLayoutDocument]:
    failed = False
    try:
        if ext == "pdf":
            return extract_pdf_document(staged_path, staging_dir / "pages")
        return extract_docx_document(staged_path)
    except Exception:  # noqa: BLE001
        failed = True
    # Raise outside the except block so PyMuPDF traceback frames release file handles on Windows.
    if failed:
        raise HTTPException(status_code=400, detail="简历文件损坏或无法解析")


async def upload_and_parse_resume(
    *,
    db: Session,
    settings: Settings,
    ai_service,
    filename: str,
    content: bytes,
    track: str = "java_backend",
) -> ResumeVersionOut:
    """Persist an uploaded PDF/DOCX resume, extract layout, and parse structured data."""
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext not in ("pdf", "docx"):
        raise HTTPException(status_code=400, detail="仅支持上传 .pdf 或 .docx 格式简历")

    settings.uploads_dir.mkdir(parents=True, exist_ok=True)
    staging_dir = settings.uploads_dir / f"tmp_{uuid4().hex}"
    staging_dir.mkdir(parents=True, exist_ok=True)
    staged_path = staging_dir / f"source.{ext}"
    final_dir: Path | None = None

    try:
        staged_path.write_bytes(content)
        plain_text, orig_layout = _extract_document(staged_path, ext, staging_dir)

        # Run async LLM parsing before opening any SQLite write transaction.
        structured, parse_warning = await parse_resume_to_structured_with_status(ai_service, plain_text)

        title = Path(filename).stem
        resume = Resume(title=title, track=track, source_file_type=ext)
        db.add(resume)
        db.flush()

        final_dir = settings.uploads_dir / f"resume_{resume.id}"
        if final_dir.exists():
            shutil.rmtree(final_dir, ignore_errors=True)
        shutil.move(str(staging_dir), str(final_dir))

        saved_path = final_dir / f"source.{ext}"
        resume.source_file_path = str(saved_path)

        version = ResumeVersion(
            resume_id=resume.id,
            version_name=f"{title}_v1",
            render_mode="template",
            template_id="minimal_dev",
            structured_json=structured.model_dump_json(),
            original_layout_json=orig_layout.model_dump_json(),
            working_docx_path=str(saved_path) if ext == "docx" else "",
        )
        db.add(version)
        db.commit()
        db.refresh(version)
        return to_version_out(db, version, parse_warning=parse_warning)
    except Exception:
        db.rollback()
        if staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)
        if final_dir is not None and final_dir.exists():
            shutil.rmtree(final_dir, ignore_errors=True)
        raise


def list_resume_versions(db: Session) -> list[ResumeVersionOut]:
    """List all resume versions ordered from most recently updated to oldest."""
    versions = (
        db.query(ResumeVersion)
        .order_by(ResumeVersion.updated_at.desc(), ResumeVersion.id.desc())
        .all()
    )
    return [to_version_out(db, v) for v in versions]


def get_resume_version(db: Session, version_id: int) -> ResumeVersionOut:
    """Fetch a single resume version by ID or raise 404."""
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")
    return to_version_out(db, version)


def fork_resume_version(db: Session, version_id: int, payload: ResumeForkRequest) -> ResumeVersionOut:
    """Clone an existing resume version into a new independent version."""
    src = db.get(ResumeVersion, version_id)
    if src is None:
        raise HTTPException(status_code=404, detail="源简历版本不存在")
    forked = ResumeVersion(
        resume=src.resume,
        resume_id=src.resume_id,
        version_name=payload.version_name,
        render_mode=src.render_mode,
        template_id=payload.template_id or src.template_id,
        bound_job_id=src.bound_job_id,
        structured_json=src.structured_json,
        original_layout_json=src.original_layout_json,
        working_docx_path="",
    )
    db.add(forked)
    db.flush()
    if src.resume.source_file_type == "docx":
        _sync_working_docx(forked, _load_original(forked))
    db.commit()
    db.refresh(forked)
    return to_version_out(db, forked)


def update_resume_version_meta(
    db: Session, version_id: int, payload: ResumeVersionMetaUpdate
) -> ResumeVersionOut:
    """Update version metadata such as name, render mode, template, or bound job."""
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")
    if payload.version_name is not None:
        version.version_name = payload.version_name
    if payload.render_mode is not None:
        version.render_mode = payload.render_mode
    if payload.template_id is not None:
        version.template_id = payload.template_id
    if payload.clear_bound_job:
        version.bound_job_id = None
    elif payload.bound_job_id is not None:
        if db.get(JobPosting, payload.bound_job_id) is None:
            raise HTTPException(status_code=404, detail="关联的目标 JD 不存在")
        version.bound_job_id = payload.bound_job_id
    db.commit()
    db.refresh(version)
    return to_version_out(db, version)


def _apply_structured_block_edit(data: ResumeStructuredData, block_id: str, new_text: str) -> bool:
    if block_id.startswith("profile."):
        field = block_id.split(".", 1)[1]
        if field in type(data.profile).model_fields:
            setattr(data.profile, field, new_text)
            return True
    for item in data.skills + data.awards:
        if item.block_id == block_id:
            item.text = new_text
            return True
    for edu in data.education:
        if edu.block_id == block_id:
            edu.highlights = new_text
            return True
    for section in (data.experiences, data.projects):
        for exp in section:
            if exp.block_id == block_id:
                exp.organization = new_text
                return True
            for b in exp.bullets:
                if b.block_id == block_id:
                    b.text = new_text
                    return True
    return False


def _structured_block_exists(data: ResumeStructuredData, block_id: str) -> bool:
    if block_id.startswith("profile."):
        field = block_id.split(".", 1)[1]
        return field in type(data.profile).model_fields
    if any(item.block_id == block_id for item in data.skills + data.awards):
        return True
    if any(edu.block_id == block_id for edu in data.education):
        return True
    for section in (data.experiences, data.projects):
        for exp in section:
            if exp.block_id == block_id or any(b.block_id == block_id for b in exp.bullets):
                return True
    return False


def _distribute_lines_to_slots(new_text: str, count: int) -> list[str]:
    """Map multiline text onto `count` slots: pad blanks if fewer lines, join tail if more."""
    if count <= 1:
        return [new_text]
    lines = new_text.replace("\r\n", "\n").split("\n")
    if len(lines) <= count:
        return [lines[i] if i < len(lines) else "" for i in range(count)]
    return [*lines[: count - 1], "\n".join(lines[count - 1 :])]


def update_resume_block(
    db: Session, version_id: int, payload: ResumeBlockUpdate
) -> ResumeVersionOut:
    """Update a block in template or original_style mode, optionally saving a snapshot first."""
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")

    prev_structured_json = version.structured_json
    prev_original_layout_json = version.original_layout_json

    if payload.mode == "template":
        structured = _load_structured(version)
        if not _apply_structured_block_edit(structured, payload.block_id, payload.new_text):
            raise HTTPException(status_code=404, detail=f"未找到结构化块 {payload.block_id}")
        version.structured_json = structured.model_dump_json()
    else:
        orig = _load_original(version)
        if orig is None:
            raise HTTPException(status_code=400, detail="当前版本无原样式布局数据")
        matched = False
        for page in orig.pages:
            for blk in page.blocks:
                if blk.block_id == payload.block_id:
                    blk.text = payload.new_text
                    blk.edited = True
                    blk.hidden = False
                    if "\n" in payload.new_text:
                        blk.single_line = False
                    if payload.font_size is not None:
                        blk.font_size = payload.font_size
                    matched = True
        if not matched:
            raise HTTPException(status_code=404, detail=f"未找到原样式块 {payload.block_id}")
        version.original_layout_json = orig.model_dump_json()
        _sync_working_docx(version, orig)

    if payload.create_snapshot:
        snap = ResumeSnapshot(
            version_id=version.id,
            structured_json=prev_structured_json,
            original_layout_json=prev_original_layout_json,
            change_summary=payload.change_summary or f"编辑 {payload.block_id}",
        )
        db.add(snap)

    db.commit()
    db.refresh(version)
    return to_version_out(db, version)


def update_resume_blocks(
    db: Session, version_id: int, payload: ResumeRegionUpdate
) -> ResumeVersionOut:
    """Atomically update one or multiple selected blocks (e.g. from marquee box selection)."""
    ordered_ids = list(dict.fromkeys(bid for bid in payload.block_ids if bid))
    if not ordered_ids:
        raise HTTPException(status_code=400, detail="请至少选择一个编辑块")

    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")

    prev_structured_json = version.structured_json
    prev_original_layout_json = version.original_layout_json

    if payload.mode == "template":
        structured = _load_structured(version)
        for bid in ordered_ids:
            if not _structured_block_exists(structured, bid):
                raise HTTPException(status_code=404, detail=f"未找到结构化块 {bid}")
        slot_texts = _distribute_lines_to_slots(payload.new_text, len(ordered_ids))
        for bid, text_val in zip(ordered_ids, slot_texts, strict=True):
            _apply_structured_block_edit(structured, bid, text_val)
        version.structured_json = structured.model_dump_json()
    else:
        orig = _load_original(version)
        if orig is None:
            raise HTTPException(status_code=400, detail="当前版本无原样式布局数据")

        block_map = {
            blk.block_id: (page.page_index, blk)
            for page in orig.pages
            for blk in page.blocks
        }
        for bid in ordered_ids:
            if bid not in block_map:
                raise HTTPException(status_code=404, detail=f"未找到原样式块 {bid}")

        selected_blocks = [block_map[bid][1] for bid in ordered_ids]
        if len(selected_blocks) == 1:
            primary = selected_blocks[0]
            primary.text = payload.new_text
            primary.edited = True
            primary.hidden = False
            if "\n" in payload.new_text:
                primary.single_line = False
            if payload.font_size is not None:
                primary.font_size = payload.font_size
        elif orig.source_type == "pdf":
            page_indices = {block_map[bid][0] for bid in ordered_ids}
            if len(page_indices) > 1:
                raise HTTPException(status_code=400, detail="跨页框选暂不支持合并，请逐页框选编辑")
            min_x = min(b.x for b in selected_blocks)
            min_y = min(b.y for b in selected_blocks)
            max_x = max(b.x + b.width for b in selected_blocks)
            max_y = max(b.y + b.height for b in selected_blocks)

            primary = selected_blocks[0]
            primary.x = round(min_x, 2)
            primary.y = round(min_y, 2)
            primary.width = round(max(max_x - min_x, 1.0), 2)
            primary.height = round(max(max_y - min_y, 1.0), 2)
            primary.text = payload.new_text
            primary.edited = True
            primary.hidden = False
            primary.single_line = False
            if payload.font_size is not None:
                primary.font_size = payload.font_size

            for absorbed in selected_blocks[1:]:
                absorbed.hidden = True
                absorbed.edited = True
                absorbed.text = ""
        else:
            slot_texts = _distribute_lines_to_slots(payload.new_text, len(selected_blocks))
            for blk, text_val in zip(selected_blocks, slot_texts, strict=True):
                blk.text = text_val
                blk.edited = True
                blk.hidden = False
                if payload.font_size is not None:
                    blk.font_size = payload.font_size

        version.original_layout_json = orig.model_dump_json()
        _sync_working_docx(version, orig)

    if payload.create_snapshot:
        default_summary = (
            f"编辑 {ordered_ids[0]}"
            if len(ordered_ids) == 1
            else f"框选编辑 {len(ordered_ids)} 个区域块"
        )
        snap = ResumeSnapshot(
            version_id=version.id,
            structured_json=prev_structured_json,
            original_layout_json=prev_original_layout_json,
            change_summary=payload.change_summary or default_summary,
        )
        db.add(snap)

    db.commit()
    db.refresh(version)
    return to_version_out(db, version)


async def reparse_resume_version(
    *,
    db: Session,
    settings: Settings,
    ai_service,
    version_id: int,
) -> ResumeVersionOut:
    """Re-extract original layout from source file and re-parse structured data with current AI config."""
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")

    src_path_str = version.resume.source_file_path if version.resume else ""
    src_path = Path(src_path_str) if src_path_str else None
    if src_path is None or not src_path.exists():
        raise HTTPException(status_code=400, detail="原始简历文件不存在，无法重新解析")

    ext = (version.resume.source_file_type or src_path.suffix).lower().lstrip(".")
    if ext not in ("pdf", "docx"):
        raise HTTPException(status_code=400, detail="仅支持重新解析 .pdf 或 .docx 格式简历")

    staging_dir = settings.uploads_dir / f"tmp_reparse_{uuid4().hex}"
    staging_dir.mkdir(parents=True, exist_ok=True)
    try:
        plain_text, orig_layout = _extract_document(src_path, ext, staging_dir)
        structured, parse_warning = await parse_resume_to_structured_with_status(ai_service, plain_text)

        prev_structured_json = version.structured_json
        prev_original_layout_json = version.original_layout_json

        if ext == "pdf":
            staged_pages = staging_dir / "pages"
            target_pages = settings.uploads_dir / f"resume_{version.resume_id}" / "pages"
            target_pages.mkdir(parents=True, exist_ok=True)
            new_names = set()
            if staged_pages.exists():
                for item in staged_pages.iterdir():
                    if item.is_file():
                        shutil.copy2(item, target_pages / item.name)
                        new_names.add(item.name)
            for existing in target_pages.iterdir():
                if existing.is_file() and existing.name not in new_names:
                    existing.unlink(missing_ok=True)

        snap = ResumeSnapshot(
            version_id=version.id,
            structured_json=prev_structured_json,
            original_layout_json=prev_original_layout_json,
            change_summary="AI 重新解析前自动备份",
        )
        db.add(snap)

        version.structured_json = structured.model_dump_json()
        version.original_layout_json = orig_layout.model_dump_json()
        if ext == "docx":
            _sync_working_docx(version, orig_layout)

        db.commit()
        db.refresh(version)
        return to_version_out(db, version, parse_warning=parse_warning)
    except Exception:
        db.rollback()
        raise
    finally:
        if staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)


def list_resume_snapshots(db: Session, version_id: int) -> list[ResumeSnapshotOut]:
    """List snapshots for a resume version ordered newest first."""
    snaps = (
        db.query(ResumeSnapshot)
        .filter(ResumeSnapshot.version_id == version_id)
        .order_by(ResumeSnapshot.created_at.desc(), ResumeSnapshot.id.desc())
        .all()
    )
    return [
        ResumeSnapshotOut(
            id=s.id,
            version_id=s.version_id,
            change_summary=s.change_summary,
            created_at=s.created_at,
        )
        for s in snaps
    ]


def restore_resume_snapshot(db: Session, version_id: int, snapshot_id: int) -> ResumeVersionOut:
    """Restore structured and original-layout state from a snapshot and sync working .docx."""
    version = db.get(ResumeVersion, version_id)
    snap = db.get(ResumeSnapshot, snapshot_id)
    if version is None or snap is None or snap.version_id != version.id:
        raise HTTPException(status_code=404, detail="快照不存在")
    version.structured_json = snap.structured_json
    version.original_layout_json = snap.original_layout_json
    _sync_working_docx(version, _load_original(version))
    db.commit()
    db.refresh(version)
    return to_version_out(db, version)
