"""简历导出器与原样式 HTML 渲染测试：覆盖 PDF/PNG 导出下载、模板切换、LibreOffice 缺失/失败降级至 Playwright、格式校验及单页防溢出。

Mock/Fixture 策略：
- 通过 dependency_overrides 注入 StaticAI 返回固定简历 JSON，避免真实 LLM 调用。
- 使用 monkeypatch 模拟 shutil.which 与 subprocess.run 异常来验证 LibreOffice 降级分支。
"""

from pathlib import Path
import json
import subprocess
import docx
from docx.shared import Pt, RGBColor
import pymupdf as fitz

from app.resume.router import get_ai_service_dep


# 静态 Mock AI，仅返回固定结构化简历 JSON 用于支撑上传与导出测试
class StaticAI:
    async def chat_completion(self, messages, *, tier="primary", temperature=0.3, response_format=None):
        return json.dumps(
            {
                "profile": {
                    "name": "林宇",
                    "title": "Java 后端 / AI 应用开发工程师",
                    "phone": "138-0000-0000",
                    "email": "linyu@example.com",
                    "location": "北京",
                },
                "education": [
                    {
                        "block_id": "edu_1",
                        "school": "华东理工大学",
                        "degree": "本科",
                        "major": "计算机科学与技术",
                        "period": "2020.09 - 2024.06",
                        "highlights": "GPA 3.8 / 4.0",
                    }
                ],
                "skills": [
                    {"block_id": "s1", "text": "Java / JVM / Spring Boot / MySQL / Redis / Kafka"},
                    {"block_id": "s2", "text": "Python / FastAPI / RAG / Agent / LangGraph"},
                ],
                "experiences": [],
                "projects": [
                    {
                        "block_id": "p1",
                        "organization": "高并发秒杀系统",
                        "role": "后端核心研发",
                        "period": "2024.03 - 2024.09",
                        "tech_stack": "Java / Redis Lua / Kafka",
                        "bullets": [
                            {"block_id": "p1_b1", "text": "基于 Redis Lua 原子扣减 + Kafka 削峰，峰值 QPS 达 8500，超卖率为 0%。"}
                        ],
                    }
                ],
                "awards": [],
            },
            ensure_ascii=False,
        )


def _sample_pdf() -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 70), "Lin Yu Java Engineer", fontsize=14)
    data = doc.tobytes()
    doc.close()
    return data


def _sample_docx_bytes(tmp_path: Path) -> bytes:
    path = tmp_path / "sample.docx"
    d = docx.Document()
    p1 = d.add_paragraph()
    r1 = p1.add_run("林宇 · Java 后端 / AI 应用开发工程师")
    r1.bold = True
    r1.font.size = Pt(16)
    r1.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)
    d.add_paragraph("基于 Redis Lua 原子扣减 + Kafka 削峰，峰值 QPS 达 8500。")
    d.save(path)
    return path.read_bytes()


# 验证模板模式下导出 PDF 与高清 PNG 长图、下载接口文件头校验，以及切换双栏模板后重新导出
async def test_export_pdf_and_high_res_png_and_download(api_client):
    app = api_client._transport.app
    app.dependency_overrides[get_ai_service_dep] = lambda: StaticAI()

    up = await api_client.post(
        "/api/resume/upload",
        files={"file": ("linyu.pdf", _sample_pdf(), "application/pdf")},
        data={"track": "java_backend"},
    )
    assert up.status_code == 201
    vid = up.json()["id"]

    pdf_exp = await api_client.post(f"/api/resume/versions/{vid}/export", json={"format": "pdf"})
    assert pdf_exp.status_code == 200
    assert pdf_exp.json()["download_url"].endswith("/download/pdf")
    assert pdf_exp.json()["fallback_used"] is False

    pdf_dl = await api_client.get(f"/api/resume/versions/{vid}/download/pdf")
    assert pdf_dl.status_code == 200
    assert pdf_dl.content.startswith(b"%PDF")

    png_exp = await api_client.post(f"/api/resume/versions/{vid}/export", json={"format": "png"})
    assert png_exp.status_code == 200
    assert png_exp.json()["download_url"].endswith("/download/png")

    png_dl = await api_client.get(f"/api/resume/versions/{vid}/download/png")
    assert png_dl.status_code == 200
    assert png_dl.content.startswith(b"\x89PNG")

    # Switching template_id (compact_single / dual_column_tech) exports cleanly too
    patch_tpl = await api_client.patch(
        f"/api/resume/versions/{vid}",
        json={"template_id": "dual_column_tech"},
    )
    assert patch_tpl.status_code == 200
    dual_exp = await api_client.post(f"/api/resume/versions/{vid}/export", json={"format": "pdf"})
    assert dual_exp.status_code == 200
    dual_dl = await api_client.get(f"/api/resume/versions/{vid}/download/pdf")
    assert dual_dl.status_code == 200
    assert dual_dl.content.startswith(b"%PDF")


# 验证 DOCX 原样式导出在未安装 LibreOffice 或转换命令执行失败时，自动降级为 Playwright 引擎并给出提示
async def test_docx_original_style_export_falls_back_when_libreoffice_missing_or_fails(
    api_client, tmp_path: Path, monkeypatch
):
    app = api_client._transport.app
    app.dependency_overrides[get_ai_service_dep] = lambda: StaticAI()

    up = await api_client.post(
        "/api/resume/upload",
        files={
            "file": (
                "linyu.docx",
                _sample_docx_bytes(tmp_path),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"track": "java_backend"},
    )
    assert up.status_code == 201
    vid = up.json()["id"]

    mode_resp = await api_client.patch(
        f"/api/resume/versions/{vid}",
        json={"render_mode": "original_style"},
    )
    assert mode_resp.status_code == 200

    # Case 1: LibreOffice (soffice) is not installed -> automatic fallback to Playwright
    monkeypatch.setattr("app.resume.exporter.shutil.which", lambda cmd: None)
    exp1 = await api_client.post(f"/api/resume/versions/{vid}/export", json={"format": "pdf"})
    assert exp1.status_code == 200
    body1 = exp1.json()
    assert body1["fallback_used"] is True
    assert "LibreOffice" in body1["notice"]
    assert body1["engine_used"].startswith("playwright")

    dl1 = await api_client.get(f"/api/resume/versions/{vid}/download/pdf")
    assert dl1.status_code == 200
    assert dl1.content.startswith(b"%PDF")

    # Case 2: soffice exists, but subprocess.run fails -> must not 500, safely fall back
    monkeypatch.setattr("app.resume.exporter.shutil.which", lambda cmd: "C:/Program Files/LibreOffice/program/soffice.exe")

    def _fail_run(*args, **kwargs):
        raise subprocess.CalledProcessError(returncode=1, cmd=args[0])

    monkeypatch.setattr("app.resume.exporter.subprocess.run", _fail_run)
    exp2 = await api_client.post(f"/api/resume/versions/{vid}/export", json={"format": "pdf"})
    assert exp2.status_code == 200
    body2 = exp2.json()
    assert body2["fallback_used"] is True
    assert "LibreOffice" in body2["notice"]
    assert body2["engine_used"].startswith("playwright")


# 验证非法下载格式（如 docx/txt/exe/html）被 400/422 拒绝、未导出前下载返回 404 以及不存在版本导出返回 404
async def test_download_invalid_format_rejected_even_after_png_export(api_client):
    app = api_client._transport.app
    app.dependency_overrides[get_ai_service_dep] = lambda: StaticAI()

    up = await api_client.post(
        "/api/resume/upload",
        files={"file": ("linyu.pdf", _sample_pdf(), "application/pdf")},
        data={"track": "java_backend"},
    )
    assert up.status_code == 201
    vid = up.json()["id"]

    # Export PNG first so exported_image_path is populated
    png_exp = await api_client.post(f"/api/resume/versions/{vid}/export", json={"format": "png"})
    assert png_exp.status_code == 200

    # Invalid download formats must be rejected with 422/400 instead of falling into else branch
    for bad_fmt in ("docx", "txt", "exe", "html"):
        bad_dl = await api_client.get(f"/api/resume/versions/{vid}/download/{bad_fmt}")
        assert bad_dl.status_code in (400, 422), f"Expected 400/422 for {bad_fmt}, got {bad_dl.status_code}"

    # Download before export for PDF returns 404
    missing_pdf = await api_client.get(f"/api/resume/versions/{vid}/download/pdf")
    assert missing_pdf.status_code == 404

    # Export nonexistent version returns 404
    missing_ver = await api_client.post("/api/resume/versions/99999/export", json={"format": "pdf"})
    assert missing_ver.status_code == 404


# 验证原样式单页 PDF（略高于标准 A4 的 595x842pt）导出后仍保持精确 1 页，不产生空白溢出页
async def test_pdf_original_style_export_preserves_exact_single_page_without_blank_overflow(api_client):
    app = api_client._transport.app
    app.dependency_overrides[get_ai_service_dep] = lambda: StaticAI()

    # Explicitly create a 1-page 595x842 PDF (0.11pt taller than ISO A4 841.89pt)
    src_doc = fitz.open()
    page = src_doc.new_page(width=595, height=842)
    page.insert_text((50, 70), "Lin Yu Original PDF", fontsize=14)
    pdf_bytes = src_doc.tobytes()
    src_doc.close()

    up = await api_client.post(
        "/api/resume/upload",
        files={"file": ("linyu_orig.pdf", pdf_bytes, "application/pdf")},
        data={"track": "java_backend"},
    )
    assert up.status_code == 201
    vid = up.json()["id"]

    mode_resp = await api_client.patch(
        f"/api/resume/versions/{vid}",
        json={"render_mode": "original_style"},
    )
    assert mode_resp.status_code == 200

    exp_resp = await api_client.post(f"/api/resume/versions/{vid}/export", json={"format": "pdf"})
    assert exp_resp.status_code == 200

    dl_resp = await api_client.get(f"/api/resume/versions/{vid}/download/pdf")
    assert dl_resp.status_code == 200
    assert dl_resp.content.startswith(b"%PDF")

    exported_doc = fitz.open(stream=dl_resp.content, filetype="pdf")
    try:
        assert exported_doc.page_count == 1
    finally:
        exported_doc.close()


# 验证原样式 HTML 渲染仅叠加已修改和被吸收隐藏的文字块遮罩，未修改块不额外覆盖，并在缺省原图时回退到清洁底图
def test_render_original_layout_html_overlays_only_edited_and_hidden_blocks(tmp_path: Path):
    import base64
    from app.resume.schemas import OriginalBlock, OriginalLayoutDocument, OriginalPage
    from app.resume.templates import render_original_layout_html

    orig_bytes = b"\x89PNG-ORIG-PAGE"
    clean_bytes = b"\x89PNG-CLEAN-BG"
    (tmp_path / "orig_page_0.png").write_bytes(orig_bytes)
    (tmp_path / "page_0.png").write_bytes(clean_bytes)

    layout = OriginalLayoutDocument(
        source_type="pdf",
        pages=[
            OriginalPage(
                page_index=0,
                width=595.0,
                height=842.0,
                background_image="page_0.png",
                original_image="orig_page_0.png",
                blocks=[
                    OriginalBlock(
                        block_id="pdf_p0_b0",
                        text="UNEDITED_TEXT_SHOULD_NOT_OVERLAY",
                        original_text="UNEDITED_TEXT_SHOULD_NOT_OVERLAY",
                        edited=False,
                        hidden=False,
                        single_line=True,
                        x=50,
                        y=60,
                        width=200,
                        height=14,
                        font_size=11,
                    ),
                    OriginalBlock(
                        block_id="pdf_p0_b1",
                        text="EDITED_REPLACEMENT_TEXT",
                        original_text="OLD_TEXT_1",
                        edited=True,
                        hidden=False,
                        single_line=True,
                        x=50,
                        y=100,
                        width=120,
                        height=30,
                        font_size=11,
                    ),
                    OriginalBlock(
                        block_id="pdf_p0_b2",
                        text="",
                        original_text="ABSORBED_OLD_TEXT_2",
                        edited=True,
                        hidden=True,
                        single_line=False,
                        x=50,
                        y=116,
                        width=120,
                        height=14,
                        font_size=11,
                    ),
                ],
            )
        ],
    )

    html = render_original_layout_html(layout, assets_dir=tmp_path)
    orig_b64 = base64.b64encode(orig_bytes).decode("ascii")
    clean_b64 = base64.b64encode(clean_bytes).decode("ascii")

    # Page background uses orig_page_0.png
    assert f"data:image/png;base64,{orig_b64}" in html
    # Unedited block must NOT be overlaid
    assert "UNEDITED_TEXT_SHOULD_NOT_OVERLAY" not in html
    # Edited block renders clean patch from page_0.png + new text
    assert "EDITED_REPLACEMENT_TEXT" in html
    assert f"data:image/png;base64,{clean_b64}" in html
    assert "background-position:-50.0pt -100.0pt" in html
    assert "background-size:595.0pt 842.0pt" in html
    # Hidden absorbed block renders clean mask layer at z-index:1 without stale text
    assert "z-index:1;left:50.0pt;top:116.0pt" in html
    assert "ABSORBED_OLD_TEXT_2" not in html

    # Fallback: when orig_page_0.png is absent, page background falls back to page_0.png
    (tmp_path / "orig_page_0.png").unlink()
    fallback_html = render_original_layout_html(layout, assets_dir=tmp_path)
    assert f"data:image/png;base64,{clean_b64}" in fallback_html


# 验证原样式 HTML 渲染能准确保留文字块的字体族、斜体、字号、颜色与行高等 CSS 排版属性
def test_render_original_layout_html_preserves_font_family_italic_and_line_height():
    from app.resume.schemas import OriginalBlock, OriginalLayoutDocument, OriginalPage
    from app.resume.templates import render_original_layout_html

    layout = OriginalLayoutDocument(
        source_type="pdf",
        pages=[
            OriginalPage(
                page_index=0,
                width=595.0,
                height=842.0,
                blocks=[
                    OriginalBlock(
                        block_id="pdf_p0_b0",
                        text="Styled SimSun Italic",
                        original_text="Old",
                        edited=True,
                        hidden=False,
                        single_line=True,
                        x=40,
                        y=80,
                        width=200,
                        height=14,
                        font_size=11.5,
                        font_family='"SimSun", "STSong", serif',
                        color="#595959",
                        bold=False,
                        italic=True,
                        line_height=1.42,
                    )
                ],
            )
        ],
    )
    html = render_original_layout_html(layout)
    assert 'font-family:&quot;SimSun&quot;' in html
    assert "font-style:italic" in html
    assert "font-size:11.5pt" in html
    assert "color:#595959" in html
    assert "line-height:1.42" in html

