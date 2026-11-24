import asyncio
from pathlib import Path
import shutil
import subprocess
from typing import Literal
from fastapi import HTTPException
from playwright.async_api import async_playwright
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.health_service import detect_system_browser
from app.core.models import ResumeVersion
from app.resume.pdf_compositor import compose_edited_pdf_bytes, render_composed_pdf_full_png
from app.resume.schemas import ResumeExportOut
from app.resume.service import _load_original, _load_structured, ensure_pdf_block_styles
from app.resume.templates import render_original_layout_html, render_template_html


async def _render_html_with_playwright(
    html: str,
    out_path: Path,
    fmt: Literal["pdf", "png"],
    *,
    prefer_css_page_size: bool = False,
) -> str:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    browser_exe = detect_system_browser()
    async with async_playwright() as p:
        launch_kwargs: dict = {"headless": True}
        if browser_exe:
            launch_kwargs["executable_path"] = browser_exe
        browser = await p.chromium.launch(**launch_kwargs)
        try:
            page = await browser.new_page(viewport={"width": 794, "height": 1123}, device_scale_factor=2)
            await page.set_content(html, wait_until="load")
            if fmt == "pdf":
                await page.pdf(
                    path=str(out_path),
                    format="A4",
                    print_background=True,
                    prefer_css_page_size=prefer_css_page_size,
                )
            else:
                await page.screenshot(path=str(out_path), full_page=True, type="png")
        finally:
            await browser.close()
    return f"playwright ({Path(browser_exe).name if browser_exe else 'chromium'})"


def _try_libreoffice_docx_to_pdf(working_docx_path: str, out_dir: Path, out_path: Path) -> tuple[bool, bool]:
    """Attempt DOCX->PDF via LibreOffice; return (succeeded, soffice_detected)."""
    soffice = shutil.which("soffice")
    if not soffice or not working_docx_path or not Path(working_docx_path).exists():
        return False, bool(soffice)
    try:
        subprocess.run(
            [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(out_dir), working_docx_path],
            check=True,
            timeout=60,
        )
    except (subprocess.SubprocessError, OSError):
        return False, True
    generated = out_dir / f"{Path(working_docx_path).stem}.pdf"
    if generated.exists():
        shutil.move(str(generated), str(out_path))
        return True, True
    return False, True


async def export_resume_version(
    *, db: Session, settings: Settings, version_id: int, fmt: Literal["pdf", "png"]
) -> ResumeExportOut:
    """Export a resume version to A4 PDF or high-DPI full-page PNG and persist output path."""
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")

    out_dir = settings.exports_dir / f"version_{version.id}"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"resume.{fmt}"

    fallback_used = False
    notice = ""
    engine_used = ""

    orig = _load_original(version)
    if orig is not None:
        ensure_pdf_block_styles(version, orig)

        if orig.source_type == "pdf":
            src_pdf = Path(version.resume.source_file_path) if version.resume and version.resume.source_file_path else None
            if src_pdf is not None and src_pdf.exists():
                if fmt == "pdf":
                    pdf_bytes = await asyncio.to_thread(compose_edited_pdf_bytes, src_pdf, orig)
                    out_path.write_bytes(pdf_bytes)
                    engine_used = "pymupdf-vector"
                else:
                    await asyncio.to_thread(render_composed_pdf_full_png, src_pdf, orig, out_path)
                    engine_used = "pymupdf-render"
            else:
                assets_dir = settings.uploads_dir / f"resume_{version.resume_id}" / "pages"
                html = render_original_layout_html(orig, assets_dir=assets_dir)
                engine_used = await _render_html_with_playwright(
                    html,
                    out_path,
                    fmt,
                    prefer_css_page_size=True,
                )
        elif fmt == "pdf":
            converted, soffice_detected = await asyncio.to_thread(
                _try_libreoffice_docx_to_pdf, version.working_docx_path, out_dir, out_path
            )
            if converted:
                engine_used = "libreoffice"
            else:
                fallback_used = True
                notice = (
                    "LibreOffice 转换失败，已自动降级为保真 HTML + Playwright 渲染导出。"
                    if soffice_detected
                    else "本机未检测到 LibreOffice，已自动降级为保真 HTML + Playwright 渲染导出。"
                )
                html = render_original_layout_html(orig)
                engine_used = await _render_html_with_playwright(html, out_path, fmt)
        else:
            html = render_original_layout_html(orig)
            engine_used = await _render_html_with_playwright(html, out_path, fmt)
    elif version.render_mode == "original_style":
        raise HTTPException(status_code=400, detail="当前版本无原样式布局数据")
    else:
        structured = _load_structured(version)
        html = render_template_html(structured, template_id=version.template_id)
        engine_used = await _render_html_with_playwright(html, out_path, fmt)

    if fmt == "pdf":
        version.exported_pdf_path = str(out_path)
    else:
        version.exported_image_path = str(out_path)
    db.commit()

    return ResumeExportOut(
        format=fmt,
        download_url=f"/api/resume/versions/{version.id}/download/{fmt}",
        file_path=str(out_path),
        engine_used=engine_used,
        fallback_used=fallback_used,
        notice=notice,
    )
