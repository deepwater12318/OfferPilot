"""简历工作台核心业务逻辑层。

负责串联文件提取、LLM 解析、双模数据读写、版本管理与历史快照回滚机制：
1. JD 关键词缺口比对（`compute_missing_keywords`）：识别绑定岗位 JD 中简历尚未体现的核心技术词；
2. 原子上传与事务安全（`upload_and_parse_resume`）：先写入临时 Staging 目录并完成异步 AI 解析，再开启 SQLite 事务与目录迁移，异常时自动回滚并清理磁盘残留；
3. 原样式编辑与快照回滚体系：
   - 块级快照（`original_snapshot`）：任一块首次被修改/合并时自动留档初始坐标与样式，支撑 `revert_original_block` 单块精准还原；
   - 版本级快照（`ResumeSnapshot`）：支持每次重要编辑/重解析前存盘，以及 `restore_resume_snapshot` 与 `undo_resume_version` 栈式撤回；
4. 框选区域合并（`update_resume_blocks`）：在 PDF 原样式下按字符数权重估算主字体/行高/首行缩进，隐藏被吸收子块并合为一个可多行排版的主块；
5. 按需预览缓存（`render_version_pdf_page`）：基于脏块内容的 SHA-1 摘要缓存 PyMuPDF 矢量合成 PNG，未改动页面直接复用原图。
"""

from pathlib import Path
import hashlib
import json
import shutil
from statistics import median
from uuid import uuid4
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.models import Application, JobPosting, Resume, ResumeSnapshot, ResumeVersion
from app.resume.docx_writer import write_docx_block_updates
from app.resume.extractor import (
    backfill_pdf_block_styles,
    extract_docx_document,
    extract_pdf_document,
    render_original_pdf_page_image,
)
from app.resume.parser import parse_resume_to_structured_with_status
from app.resume.pdf_compositor import render_composed_pdf_page_png
from app.resume.schemas import (
    OriginalBlock,
    OriginalLayoutDocument,
    ResumeBlockUpdate,
    ResumeForkRequest,
    ResumeRegionUpdate,
    ResumeSnapshotOut,
    ResumeStructuredData,
    ResumeVersionMetaUpdate,
    ResumeVersionOut,
)

# 面向 Java 后端与 AI 大模型工程岗位的高频核心技术词库（用于 JD 关键词缺口比对）
TECH_KEYWORDS = [
    "Java", "JVM", "Spring Boot", "Spring Cloud", "MySQL", "Redis", "Kafka", "RocketMQ",
    "RabbitMQ", "Netty", "Dubbo", "Elasticsearch", "Docker", "Kubernetes", "K8s", "Linux",
    "Python", "FastAPI", "RAG", "Agent", "LangChain", "LangGraph", "MCP", "LLM", "Prompt",
    "Milvus", "LanceDB", "Vector", "Embedding", "Rerank", "PyTorch", "vLLM", "高并发", "分布式事务",
]


def compute_missing_keywords(structured: ResumeStructuredData, jd_text: str | None) -> list[str]:
    """返回目标岗位 JD 中出现、但当前结构化简历中尚未包含的技术关键词列表。"""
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
    """反序列化版本中存储的结构化简历 JSON。"""
    raw = json.loads(version.structured_json or "{}")
    return ResumeStructuredData.model_validate(raw) if raw else ResumeStructuredData()


def _load_original(version: ResumeVersion) -> OriginalLayoutDocument | None:
    """反序列化版本中存储的原样式版面 JSON（无原样式数据时返回 None）。"""
    raw = json.loads(version.original_layout_json or "{}")
    if not raw or "source_type" not in raw:
        return None
    return OriginalLayoutDocument.model_validate(raw)


def ensure_pdf_block_styles(version: ResumeVersion, orig: OriginalLayoutDocument | None) -> bool:
    """对历史遗留 PDF 版本执行懒回填，补齐缺失的 font_family/italic/line_height 等样式字段。"""
    if orig is None or orig.source_type != "pdf":
        return False
    src_path_str = version.resume.source_file_path if version.resume else ""
    if not src_path_str:
        return False
    changed = backfill_pdf_block_styles(Path(src_path_str), orig)
    if changed:
        version.original_layout_json = orig.model_dump_json()
    return changed


def _snapshot_block_state(blk: OriginalBlock) -> None:
    """在块首次被编辑或合并前保存其初始几何位置与字体属性（仅首次写入，防止后续二次编辑覆盖原貌）。"""
    if blk.original_snapshot is not None:
        return
    blk.original_snapshot = {
        "x": blk.x,
        "y": blk.y,
        "width": blk.width,
        "height": blk.height,
        "font_size": blk.font_size,
        "font_family": blk.font_family,
        "raw_font_name": blk.raw_font_name,
        "latin_font_name": blk.latin_font_name,
        "color": blk.color,
        "bold": blk.bold,
        "italic": blk.italic,
        "line_height": blk.line_height,
        "baseline_y": blk.baseline_y,
        "text_indent": blk.text_indent,
        "single_line": blk.single_line,
    }


def _restore_block_from_snapshot(blk: OriginalBlock) -> None:
    """利用 `original_snapshot` 与 `original_text` 将块完整恢复到未编辑前的原始状态。"""
    if blk.original_text:
        blk.text = blk.original_text
    blk.edited = False
    blk.hidden = False
    snap = blk.original_snapshot
    if isinstance(snap, dict):
        for field in (
            "x",
            "y",
            "width",
            "height",
            "font_size",
            "font_family",
            "raw_font_name",
            "latin_font_name",
            "color",
            "bold",
            "italic",
            "line_height",
            "baseline_y",
            "text_indent",
            "single_line",
        ):
            if field in snap:
                setattr(blk, field, snap[field])
        blk.original_snapshot = None


def _compute_dominant_style_and_line_height(
    blocks: list[OriginalBlock],
) -> tuple[float, str, str, str, str, bool, bool, float, float, float]:
    """针对框选合并的多个块，按原文字符数加权计算主字体样式、首行基线、首行缩进及真实行距比例。"""
    weights: dict[tuple[str, str, float, str, bool, bool], int] = {}
    latin_weights: dict[str, int] = {}
    for b in blocks:
        w = max(len((b.original_text or b.text).strip()), 1)
        key = (b.font_family, b.raw_font_name, b.font_size, b.color, b.bold, b.italic)
        weights[key] = weights.get(key, 0) + w
        if b.latin_font_name:
            latin_weights[b.latin_font_name] = latin_weights.get(b.latin_font_name, 0) + w
    dom_family, dom_raw_font, dom_size, dom_color, dom_bold, dom_italic = max(
        weights.items(), key=lambda item: item[1]
    )[0]
    dom_latin_font = (
        max(latin_weights.items(), key=lambda item: item[1])[0] if latin_weights else ""
    )

    def _eff_base(b: OriginalBlock) -> float:
        if b.baseline_y > b.y and b.baseline_y <= b.y + b.height + 2.0:
            return b.baseline_y
        return round(b.y + min(b.height, dom_size) * 0.85, 2)

    # 按有效基线聚类出视觉行，从而推算首行缩进（首行相对整体左边界的右移量）与相邻行基线间距
    sorted_by_row = sorted(blocks, key=lambda b: (_eff_base(b), b.x))
    row_groups: list[list[OriginalBlock]] = []
    row_bases: list[float] = []
    tol = max(dom_size * 0.45, 3.5)
    for b in sorted_by_row:
        b_base = _eff_base(b)
        if not row_bases or abs(b_base - row_bases[-1]) > tol:
            row_groups.append([b])
            row_bases.append(b_base)
        else:
            row_groups[-1].append(b)

    top_baseline_y = row_bases[0] if row_bases else 0.0
    min_x = min(b.x for b in blocks)
    first_row_min_x = (
        min(b.x + (b.text_indent if b.text_indent > 0 else 0.0) for b in row_groups[0])
        if row_groups
        else min_x
    )
    text_indent = (
        round(first_row_min_x - min_x, 2)
        if len(row_groups) >= 2 and (first_row_min_x - min_x) >= 4.0
        else float(blocks[0].text_indent or 0.0)
    )

    # 取有效行距的中位数除以主字号，避免段间空行干扰正常行高估算
    if len(row_bases) >= 2:
        deltas = [
            row_bases[i + 1] - row_bases[i]
            for i in range(len(row_bases) - 1)
            if dom_size * 0.9 <= (row_bases[i + 1] - row_bases[i]) <= dom_size * 2.5
        ]
        if deltas:
            dom_lh = round(max(1.08, min(median(deltas) / max(dom_size, 1.0), 1.8)), 2)
        else:
            dom_lh = 1.25
    else:
        positive_lhs = [b.line_height for b in blocks if b.line_height > 0]
        dom_lh = positive_lhs[0] if positive_lhs else 1.25

    return (
        dom_size,
        dom_family,
        dom_raw_font,
        dom_latin_font,
        dom_color,
        dom_bold,
        dom_italic,
        dom_lh,
        top_baseline_y,
        text_indent,
    )


def _sync_working_docx(version: ResumeVersion, orig: OriginalLayoutDocument | None) -> None:
    """将所有原样式块文本同步回写到当前版本专属的 `.docx` 工作副本中（供 LibreOffice 导出使用）。"""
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
    """将 ORM `ResumeVersion` 组装为接口响应模型，并实时计算绑定 JD 的关键词缺口。"""
    structured = _load_structured(version)
    original = _load_original(version)
    jd_text = None
    if version.bound_job_id:
        job = db.get(JobPosting, version.bound_job_id)
        if job is not None:
            jd_text = job.jd_text
    missing = compute_missing_keywords(structured, jd_text)
    effective_mode = "original_style" if original is not None else version.render_mode
    return ResumeVersionOut(
        id=version.id,
        resume_id=version.resume_id,
        title=version.resume.title,
        track=version.resume.track,
        source_file_type=version.resume.source_file_type,
        version_name=version.version_name,
        render_mode=effective_mode,  # type: ignore[arg-type]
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
    """根据扩展名分发 PDF/DOCX 版面提取逻辑，并在 except 块外部抛错以释放 Windows 文件句柄。"""
    failed = False
    try:
        if ext == "pdf":
            return extract_pdf_document(staged_path, staging_dir / "pages")
        return extract_docx_document(staged_path)
    except Exception:  # noqa: BLE001
        failed = True
    # 在 except 作用域外抛出 HTTPException，确保 PyMuPDF traceback 栈帧释放文件句柄（防止 Windows 删除 tmp 目录报 WinError 32）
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
    """持久化上传的 PDF/DOCX 简历，提取原样式版面并调用 AI 解析生成初始 v1 版本。"""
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

        # 在开启 SQLite 写事务之前先完成异步 LLM 解析，避免长时间持有数据库写锁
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
            render_mode="original_style",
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
        # 失败时回滚数据库并清理临时/正式上传目录，防止脏文件残留
        db.rollback()
        if staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)
        if final_dir is not None and final_dir.exists():
            shutil.rmtree(final_dir, ignore_errors=True)
        raise


def list_resume_versions(db: Session) -> list[ResumeVersionOut]:
    """按最近更新时间倒序列出全部简历版本（顺带触发历史 PDF 样式懒回填）。"""
    versions = (
        db.query(ResumeVersion)
        .order_by(ResumeVersion.updated_at.desc(), ResumeVersion.id.desc())
        .all()
    )
    any_backfilled = False
    for v in versions:
        orig = _load_original(v)
        if ensure_pdf_block_styles(v, orig):
            any_backfilled = True
    if any_backfilled:
        db.commit()
    return [to_version_out(db, v) for v in versions]


def get_resume_version(db: Session, version_id: int) -> ResumeVersionOut:
    """按 ID 获取单个简历版本详情（不存在时抛出 404）。"""
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")
    orig = _load_original(version)
    if ensure_pdf_block_styles(version, orig):
        db.commit()
        db.refresh(version)
    return to_version_out(db, version)


def delete_resume_version(db: Session, settings: Settings, version_id: int) -> None:
    """删除简历版本，解除投递关联并清理版本导出目录、工作副本 DOCX 与孤儿父简历目录。"""
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")

    resume_id = version.resume_id
    parent_resume = version.resume
    working_docx = version.working_docx_path
    src_path = parent_resume.source_file_path if parent_resume else ""

    # 解除投递记录对该版本的引用外键，避免外键约束冲突或级联误删投递记录
    db.query(Application).filter(Application.resume_version_id == version_id).update(
        {Application.resume_version_id: None}
    )
    db.delete(version)
    db.flush()

    remaining_count = (
        db.query(ResumeVersion).filter(ResumeVersion.resume_id == resume_id).count()
    )
    delete_upload_dir = False
    if remaining_count == 0 and parent_resume is not None:
        db.delete(parent_resume)
        delete_upload_dir = True

    db.commit()

    exports_root = settings.exports_dir.resolve()
    version_export_dir = (exports_root / f"version_{version_id}").resolve()
    if version_export_dir.is_relative_to(exports_root) and version_export_dir.exists():
        shutil.rmtree(version_export_dir, ignore_errors=True)

    uploads_root = settings.uploads_dir.resolve()
    if working_docx:
        working_path = Path(working_docx).resolve()
        src_resolved = Path(src_path).resolve() if src_path else None
        if (
            working_path.is_relative_to(uploads_root)
            and (src_resolved is None or working_path != src_resolved)
            and working_path.exists()
        ):
            try:
                working_path.unlink(missing_ok=True)
            except OSError:
                pass

    if delete_upload_dir:
        resume_upload_dir = (uploads_root / f"resume_{resume_id}").resolve()
        if resume_upload_dir.is_relative_to(uploads_root) and resume_upload_dir.exists():
            shutil.rmtree(resume_upload_dir, ignore_errors=True)


def fork_resume_version(db: Session, version_id: int, payload: ResumeForkRequest) -> ResumeVersionOut:
    """将现有简历版本克隆为一个独立的新版本（DOCX 会同步生成独立的 working_docx 副本）。"""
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
    """更新版本元数据（版本名称、渲染模式、模板 ID、绑定或解绑目标 JD）。"""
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
    """在 `ResumeStructuredData` 中按 block_id 定位并更新对应字段或条目文本。"""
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
    """校验给定 block_id 是否存在于结构化简历数据中。"""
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
    """将多行文本均匀映射到 `count` 个顺序槽位：行数不足补空串，超出则把余下全部合并进最后一个槽位。"""
    if count <= 1:
        return [new_text]
    lines = new_text.replace("\r\n", "\n").split("\n")
    if len(lines) <= count:
        return [lines[i] if i < len(lines) else "" for i in range(count)]
    return [*lines[: count - 1], "\n".join(lines[count - 1 :])]


def _apply_single_original_block_edit(
    blk: OriginalBlock,
    new_text: str,
    font_size: float | None,
    bold: bool | None,
) -> None:
    """更新单个原样式块的文本与字号/加粗样式，并在首次修改前留存 `original_snapshot`。"""
    _snapshot_block_state(blk)
    blk.text = new_text
    blk.edited = True
    blk.hidden = False
    if "\n" in new_text:
        blk.single_line = False
        if blk.line_height <= 1.15:
            blk.line_height = 1.25
    if font_size is not None:
        blk.font_size = font_size
    if bold is not None:
        blk.bold = bold


def update_resume_block(
    db: Session, version_id: int, payload: ResumeBlockUpdate
) -> ResumeVersionOut:
    """在模板模式或原样式模式下更新单个文本块，并按需创建编辑前版本快照。"""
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
        if ensure_pdf_block_styles(version, orig):
            prev_original_layout_json = version.original_layout_json
        matched = False
        for page in orig.pages:
            for blk in page.blocks:
                if blk.block_id == payload.block_id:
                    _apply_single_original_block_edit(
                        blk, payload.new_text, payload.font_size, payload.bold
                    )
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
    """原子更新单个或多个选定块（如前端框选区域改写）。

    - PDF 原样式多块选中：取第一个块作为主块，合并包围盒坐标并继承加权主样式，被吸收的子块标记 `hidden=True` 并记入 `merged_block_ids`；
    - DOCX/模板多块选中：按换行顺序通过 `_distribute_lines_to_slots` 分配回对应段落槽位。
    """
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
        if ensure_pdf_block_styles(version, orig):
            prev_original_layout_json = version.original_layout_json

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
            _apply_single_original_block_edit(
                selected_blocks[0], payload.new_text, payload.font_size, payload.bold
            )
        elif orig.source_type == "pdf":
            page_indices = {block_map[bid][0] for bid in ordered_ids}
            if len(page_indices) > 1:
                raise HTTPException(status_code=400, detail="跨页框选暂不支持合并，请逐页框选编辑")

            (
                dom_size,
                dom_family,
                dom_raw_font,
                dom_latin_font,
                dom_color,
                dom_bold,
                dom_italic,
                dom_lh,
                top_baseline_y,
                text_indent,
            ) = _compute_dominant_style_and_line_height(selected_blocks)
            min_x = min(b.x for b in selected_blocks)
            min_y = min(b.y for b in selected_blocks)
            max_x = max(b.x + b.width for b in selected_blocks)
            max_y = max(b.y + b.height for b in selected_blocks)

            primary = selected_blocks[0]
            _snapshot_block_state(primary)

            # 依次快照并隐藏其余子块，将其 ID 归并至主块的 merged_block_ids 以支持整组单块还原
            absorbed_ids = list(primary.merged_block_ids)
            for absorbed in selected_blocks[1:]:
                _snapshot_block_state(absorbed)
                absorbed_ids.append(absorbed.block_id)
                absorbed_ids.extend(absorbed.merged_block_ids)
                absorbed.merged_block_ids = []
                absorbed.hidden = True
                absorbed.edited = True
                absorbed.text = ""

            primary.x = round(min_x, 2)
            primary.y = round(min_y, 2)
            primary.width = round(max(max_x - min_x, 1.0), 2)
            primary.height = round(max(max_y - min_y, 1.0), 2)
            primary.text = payload.new_text
            primary.edited = True
            primary.hidden = False
            primary.single_line = False
            primary.font_size = payload.font_size if payload.font_size is not None else dom_size
            primary.font_family = dom_family
            primary.raw_font_name = dom_raw_font
            primary.latin_font_name = dom_latin_font
            primary.color = dom_color
            primary.bold = payload.bold if payload.bold is not None else dom_bold
            primary.italic = dom_italic
            primary.line_height = dom_lh
            primary.baseline_y = top_baseline_y
            primary.text_indent = text_indent
            primary.merged_block_ids = list(dict.fromkeys(absorbed_ids))
        else:
            slot_texts = _distribute_lines_to_slots(payload.new_text, len(selected_blocks))
            for blk, text_val in zip(selected_blocks, slot_texts, strict=True):
                _apply_single_original_block_edit(blk, text_val, payload.font_size, payload.bold)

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
    """从磁盘源文件重新提取版面并使用当前 AI 配置重新结构化解析（覆盖前自动生成备份快照）。"""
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
        # 清理旧预览缓存，确保下次访问 rendered-page 重新按新布局渲染
        preview_dir = settings.exports_dir / f"version_{version.id}" / "preview"
        if preview_dir.exists():
            shutil.rmtree(preview_dir, ignore_errors=True)
        db.refresh(version)
        return to_version_out(db, version, parse_warning=parse_warning)
    except Exception:
        db.rollback()
        raise
    finally:
        if staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)


def list_resume_snapshots(db: Session, version_id: int) -> list[ResumeSnapshotOut]:
    """按创建时间倒序列出指定简历版本的历史快照列表。"""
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
    """将版本恢复到指定快照（保留快照记录本身，并同步回写 DOCX 工作副本）。"""
    version = db.get(ResumeVersion, version_id)
    snap = db.get(ResumeSnapshot, snapshot_id)
    if version is None or snap is None or snap.version_id != version.id:
        raise HTTPException(status_code=404, detail="快照不存在")
    version.structured_json = snap.structured_json
    version.original_layout_json = snap.original_layout_json
    restored_orig = _load_original(version)
    ensure_pdf_block_styles(version, restored_orig)
    _sync_working_docx(version, restored_orig)
    db.commit()
    db.refresh(version)
    return to_version_out(db, version)


def undo_resume_version(db: Session, version_id: int) -> ResumeVersionOut:
    """弹出（Pop）最近一次快照并恢复状态，实现逐级向后撤回（Undo）。"""
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")

    snap = (
        db.query(ResumeSnapshot)
        .filter(ResumeSnapshot.version_id == version_id)
        .order_by(ResumeSnapshot.created_at.desc(), ResumeSnapshot.id.desc())
        .first()
    )
    if snap is None:
        raise HTTPException(status_code=404, detail="没有可撤回的历史记录")

    version.structured_json = snap.structured_json
    version.original_layout_json = snap.original_layout_json
    restored_orig = _load_original(version)
    ensure_pdf_block_styles(version, restored_orig)
    _sync_working_docx(version, restored_orig)
    db.delete(snap)
    db.commit()
    db.refresh(version)
    return to_version_out(db, version)


def revert_original_block(db: Session, version_id: int, block_id: str) -> ResumeVersionOut:
    """将单个已修改的原样式块（及其框选合并吸收的全部子块）精准还原为原始文本与像素状态。

    还原前会自动创建一条版本快照，避免误点还原后无法用 Undo 找回。
    """
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")

    orig = _load_original(version)
    if orig is None:
        raise HTTPException(status_code=400, detail="当前版本无原样式布局数据")

    ensure_pdf_block_styles(version, orig)
    prev_structured_json = version.structured_json
    prev_original_layout_json = version.original_layout_json

    block_map = {
        blk.block_id: blk
        for page in orig.pages
        for blk in page.blocks
    }
    target = block_map.get(block_id)
    if target is None:
        raise HTTPException(status_code=404, detail=f"未找到原样式块 {block_id}")

    snap = ResumeSnapshot(
        version_id=version.id,
        structured_json=prev_structured_json,
        original_layout_json=prev_original_layout_json,
        change_summary=f"还原原文 {block_id}",
    )
    db.add(snap)

    absorbed_ids = list(target.merged_block_ids)
    _restore_block_from_snapshot(target)
    target.merged_block_ids = []
    for absorbed_id in absorbed_ids:
        child = block_map.get(absorbed_id)
        if child is not None:
            _restore_block_from_snapshot(child)
            child.merged_block_ids = []

    version.original_layout_json = orig.model_dump_json()
    ensure_pdf_block_styles(version, orig)
    _sync_working_docx(version, orig)
    db.commit()
    db.refresh(version)
    return to_version_out(db, version)


def render_version_pdf_page(
    db: Session, settings: Settings, version_id: int, page_index: int
) -> Path:
    """返回指定 PDF 页面的原生渲染 PNG 路径（未改动页面直出原始底图，有改动则按脏块 SHA-1 缓存矢量合成图）。"""
    if page_index < 0:
        raise HTTPException(status_code=400, detail="无效的页面索引")
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")

    orig = _load_original(version)
    if orig is None or orig.source_type != "pdf":
        raise HTTPException(status_code=404, detail="当前版本不是 PDF 原样式文档")

    if ensure_pdf_block_styles(version, orig):
        db.commit()
        db.refresh(version)

    page_model = next((p for p in orig.pages if p.page_index == page_index), None)
    if page_model is None:
        raise HTTPException(status_code=404, detail="页面不存在")

    resume_dir = (settings.uploads_dir / f"resume_{version.resume_id}").resolve()
    pages_dir = (resume_dir / "pages").resolve()
    src_str = version.resume.source_file_path if version.resume else ""
    src_pdf = Path(src_str) if src_str else (resume_dir / "source.pdf")

    dirty_payload = [b.model_dump() for b in page_model.blocks if b.edited or b.hidden]
    # 无任何修改或隐藏块时，直接返回 100% 原始 PNG 零开销预览
    if not dirty_payload:
        orig_name = page_model.original_image or f"orig_page_{page_index}.png"
        orig_path = (pages_dir / orig_name).resolve()
        if not orig_path.is_relative_to(pages_dir):
            raise HTTPException(status_code=404, detail="原始页面图像不存在")
        if not orig_path.exists() and src_pdf.suffix.lower() == ".pdf" and src_pdf.exists():
            render_original_pdf_page_image(src_pdf, page_index, orig_path)
        if not orig_path.exists():
            raise HTTPException(status_code=404, detail="原始页面图像不存在")
        return orig_path

    if not src_pdf.exists():
        raise HTTPException(status_code=404, detail="原始 PDF 文件不存在")

    # 按当前页所有脏块的 JSON 序列化摘要生成缓存文件名，并自动淘汰同页旧摘要预览图
    digest = hashlib.sha1(
        json.dumps(dirty_payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:12]
    preview_dir = (settings.exports_dir / f"version_{version.id}" / "preview").resolve()
    preview_dir.mkdir(parents=True, exist_ok=True)
    cached_path = (preview_dir / f"p{page_index}_{digest}.png").resolve()
    if not cached_path.exists():
        for old_file in preview_dir.glob(f"p{page_index}_*.png"):
            if old_file.is_file() and old_file.resolve() != cached_path:
                old_file.unlink(missing_ok=True)
        if not render_composed_pdf_page_png(src_pdf, orig, page_index, cached_path):
            raise HTTPException(status_code=404, detail="渲染 PDF 页面失败")
    return cached_path
