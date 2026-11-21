from pathlib import Path
import docx
from docx.shared import Pt, RGBColor
import pymupdf as fitz

from app.resume.docx_writer import write_docx_block_updates
from app.resume.extractor import extract_docx_document, extract_pdf_document


def _make_sample_pdf(path: Path) -> Path:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 70), "Lin Yu - Java Backend Engineer", fontsize=16)
    page.insert_text((50, 120), "Built Redis Lua + Kafka flash sale service", fontsize=11)
    doc.save(path)
    doc.close()
    return path


def _make_sample_docx(path: Path) -> Path:
    d = docx.Document()
    p1 = d.add_paragraph()
    r1 = p1.add_run("林宇 · Java后端开发工程师")
    r1.bold = True
    r1.font.size = Pt(16)
    r1.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)

    p2 = d.add_paragraph("负责高并发秒杀系统后端开发，")
    p2.add_run("使用 Redis 和 Kafka。")

    table = d.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "技术栈"
    cell_p = table.cell(0, 1).paragraphs[0]
    cell_run = cell_p.add_run("Java / Spring Boot / MySQL / RAG")
    cell_run.bold = True
    cell_run.font.size = Pt(10.5)
    cell_run.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)
    d.save(path)
    return path


def test_extract_pdf_produces_blocks_bboxes_and_clean_bg(tmp_path: Path):
    pdf_path = _make_sample_pdf(tmp_path / "sample.pdf")
    assets_dir = tmp_path / "assets"
    plain_text, layout = extract_pdf_document(pdf_path, assets_dir)

    assert "Lin Yu" in plain_text
    assert "Redis Lua" in plain_text
    assert layout.source_type == "pdf"
    assert len(layout.pages) == 1
    assert len(layout.pages[0].blocks) >= 2
    first = layout.pages[0].blocks[0]
    assert first.block_id.startswith("pdf_p0_b")
    assert first.width > 0 and first.height > 0
    assert (assets_dir / layout.pages[0].background_image).exists()


def test_extract_docx_and_preserve_run_style_on_writeback(tmp_path: Path):
    src = _make_sample_docx(tmp_path / "sample.docx")
    plain_text, layout = extract_docx_document(src)

    assert "林宇" in plain_text
    assert "RAG" in plain_text
    assert layout.source_type == "docx"
    title_block = layout.pages[0].blocks[0]
    body_block = layout.pages[0].blocks[1]
    assert title_block.font_size == 16.0
    assert title_block.bold is True
    assert title_block.color == "#1E293B"

    table_skill_block = next(
        b for b in layout.pages[0].blocks if b.block_id == "docx_t0_r0_c1_p0"
    )
    assert table_skill_block.docx_locator == "t:0:0:1:0"
    assert table_skill_block.font_size == 10.5
    assert table_skill_block.bold is True
    assert table_skill_block.color == "#0F172A"

    out_docx = tmp_path / "edited.docx"
    write_docx_block_updates(
        src,
        out_docx,
        {
            title_block.block_id: "林宇 · Java 后端 / AI 应用开发工程师",
            body_block.block_id: "主导秒杀链路重构，QPS 从 1200 提升至 8500。",
            table_skill_block.block_id: "Java / Spring Cloud / Redis / LangGraph",
        },
    )

    reloaded = docx.Document(out_docx)
    assert reloaded.paragraphs[0].text == "林宇 · Java 后端 / AI 应用开发工程师"
    assert reloaded.paragraphs[0].runs[0].bold is True
    assert reloaded.paragraphs[0].runs[0].font.size == Pt(16)
    assert reloaded.paragraphs[0].runs[0].font.color.rgb == RGBColor(0x1E, 0x29, 0x3B)
    assert reloaded.paragraphs[1].text == "主导秒杀链路重构，QPS 从 1200 提升至 8500。"

    reloaded_cell_para = reloaded.tables[0].cell(0, 1).paragraphs[0]
    assert reloaded_cell_para.text == "Java / Spring Cloud / Redis / LangGraph"
    assert reloaded_cell_para.runs[0].bold is True
    assert reloaded_cell_para.runs[0].font.size == Pt(10.5)
    assert reloaded_cell_para.runs[0].font.color.rgb == RGBColor(0x0F, 0x17, 0x2A)
