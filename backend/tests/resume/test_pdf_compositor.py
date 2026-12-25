"""PDF 矢量合成与原样式页面渲染测试：覆盖矢量文字替换合成、编辑/撤销/还原后页面像素一致性、首行缩进提取及旧数据行高自愈。

Mock/Fixture 策略：
- 结合内存生成的矢量 PDF、真实 SQLite 会话及 _SimpleMockAI（仅返回最小结构化 JSON）测试合成管线与渲染端点。
"""

from pathlib import Path
import json
import pymupdf as fitz

from app.resume.extractor import extract_pdf_document
from app.resume.pdf_compositor import compose_edited_pdf_bytes
from app.resume.router import get_ai_service_dep
from app.resume.schemas import ResumeRegionUpdate
from app.resume.service import update_resume_blocks, upload_and_parse_resume


# 最小化 Mock AI，仅满足上传接口的结构化 JSON 解析需求
class _SimpleMockAI:
    async def chat_completion(self, messages, *, tier="primary", temperature=0.3, response_format=None):
        return json.dumps(
            {
                "profile": {"name": "林宇", "title": "Java 后端工程师"},
                "education": [],
                "skills": [],
                "experiences": [],
                "projects": [],
                "awards": [],
            },
            ensure_ascii=False,
        )


def _sample_vector_pdf_bytes() -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.draw_line((40, 95), (555, 95), color=(0.2, 0.2, 0.2), width=1.5)
    page.insert_text((50, 75), "Untouched Header Line", fontsize=14)
    page.insert_text((50, 130), "Original Editable Line One", fontsize=11, color=(0.35, 0.35, 0.35))
    page.insert_text((50, 145), "Original Continuation Line Two", fontsize=11, color=(0.35, 0.35, 0.35))
    data = doc.tobytes()
    doc.close()
    return data


# 验证矢量 PDF 合成只擦除并重绘被修改块，完整保留未修改文字与矢量分割线等图形绘制指令
def test_compose_edited_pdf_bytes_preserves_untouched_and_embeds_vector_edit(tmp_path: Path):
    src_pdf = tmp_path / "src.pdf"
    src_pdf.write_bytes(_sample_vector_pdf_bytes())

    _, layout = extract_pdf_document(src_pdf, tmp_path / "assets")
    blocks = layout.pages[0].blocks
    assert len(blocks) == 3

    target = blocks[1]
    target.original_snapshot = {
        "x": target.x,
        "y": target.y,
        "width": target.width,
        "height": target.height,
        "font_size": target.font_size,
        "font_family": target.font_family,
        "raw_font_name": target.raw_font_name,
        "latin_font_name": target.latin_font_name,
        "color": target.color,
        "bold": target.bold,
        "italic": target.italic,
        "line_height": target.line_height,
        "baseline_y": target.baseline_y,
        "text_indent": target.text_indent,
        "single_line": target.single_line,
    }
    target.text = "Updated Vector Line 9900"
    target.edited = True

    out_bytes = compose_edited_pdf_bytes(src_pdf, layout)
    assert out_bytes.startswith(b"%PDF")

    out_doc = fitz.open(stream=out_bytes, filetype="pdf")
    try:
        assert out_doc.page_count == 1
        extracted_text = out_doc[0].get_text("text").replace("\xa0", " ")
        assert "Untouched Header Line" in extracted_text
        assert "Updated Vector Line 9900" in extracted_text
        assert "Original Editable Line One" not in extracted_text
        assert len(out_doc[0].get_drawings()) >= 1
    finally:
        out_doc.close()


# 验证单块编辑、框选合并后实时渲染页（rendered-page）会反映矢量改动，而执行 undo 或 block revert 后精确恢复到原始页面字节
async def test_rendered_page_endpoint_updates_after_edit_undo_and_revert(api_client):
    app = api_client._transport.app
    app.dependency_overrides[get_ai_service_dep] = lambda: _SimpleMockAI()

    up = await api_client.post(
        "/api/resume/upload",
        files={"file": ("vector_test.pdf", _sample_vector_pdf_bytes(), "application/pdf")},
        data={"track": "java_backend"},
    )
    assert up.status_code == 201
    version = up.json()
    vid = version["id"]
    assert version["render_mode"] == "original_style"

    blocks = version["original_layout"]["pages"][0]["blocks"]
    b0, b1, b2 = blocks[0], blocks[1], blocks[2]

    orig_resp = await api_client.get(f"/api/resume/versions/{vid}/orig-page/0")
    rendered_initial = await api_client.get(f"/api/resume/versions/{vid}/rendered-page/0")
    assert orig_resp.status_code == 200
    assert rendered_initial.status_code == 200
    assert rendered_initial.content == orig_resp.content

    # Edit single block -> rendered-page reflects native vector render (differs from pristine orig-page)
    e1 = await api_client.patch(
        f"/api/resume/versions/{vid}/block",
        json={
            "block_id": b1["block_id"],
            "new_text": "Vector Edited Bullet Content",
            "mode": "original_style",
            "create_snapshot": True,
        },
    )
    assert e1.status_code == 200
    rendered_after_edit = await api_client.get(f"/api/resume/versions/{vid}/rendered-page/0")
    assert rendered_after_edit.status_code == 200
    assert rendered_after_edit.content != orig_resp.content

    # Undo -> rendered-page returns pixel-identical orig-page bytes
    u1 = await api_client.post(f"/api/resume/versions/{vid}/undo")
    assert u1.status_code == 200
    rendered_after_undo = await api_client.get(f"/api/resume/versions/{vid}/rendered-page/0")
    assert rendered_after_undo.status_code == 200
    assert rendered_after_undo.content == orig_resp.content

    # Marquee-merge two lines then revert -> rendered-page returns pixel-identical orig-page bytes
    m1 = await api_client.patch(
        f"/api/resume/versions/{vid}/blocks",
        json={
            "block_ids": [b1["block_id"], b2["block_id"]],
            "new_text": "Merged Line A\nMerged Line B",
            "mode": "original_style",
            "create_snapshot": True,
        },
    )
    assert m1.status_code == 200
    rendered_after_merge = await api_client.get(f"/api/resume/versions/{vid}/rendered-page/0")
    assert rendered_after_merge.content != orig_resp.content

    r1 = await api_client.post(f"/api/resume/versions/{vid}/blocks/{b1['block_id']}/revert")
    assert r1.status_code == 200
    rendered_after_revert = await api_client.get(f"/api/resume/versions/{vid}/rendered-page/0")
    assert rendered_after_revert.content == orig_resp.content


# 验证合并带首行缩进（如编号列表项与续行）的多行段落时，能准确提取并保留 text_indent、baseline_y 与真实行高
async def test_indented_multiline_paragraph_merge_extracts_baseline_and_text_indent(
    db_session, test_settings
):
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    # Emulate Word indented bullet item: row 1 at x=51.0, baseline=120.0; row 2 at x=26.04, baseline=134.28
    page.insert_text((51.0, 120.0), "3. First indented line with Redis and Kafka", fontsize=12)
    page.insert_text((26.04, 134.28), "continuation wrapped line at flush margin", fontsize=12)
    pdf_bytes = doc.tobytes()
    doc.close()

    version = await upload_and_parse_resume(
        db=db_session,
        settings=test_settings,
        ai_service=_SimpleMockAI(),
        filename="indented_para.pdf",
        content=pdf_bytes,
    )
    assert version.render_mode == "original_style"
    blocks = version.original_layout.pages[0].blocks
    assert len(blocks) == 2
    assert blocks[0].baseline_y > 0

    merged = update_resume_blocks(
        db_session,
        version.id,
        ResumeRegionUpdate(
            block_ids=[blocks[0].block_id, blocks[1].block_id],
            new_text="3. Updated indented first line\nwrapped continuation line",
            mode="original_style",
            create_snapshot=True,
        ),
    )
    primary = merged.original_layout.pages[0].blocks[0]
    assert abs(primary.text_indent - 24.96) < 0.2
    assert abs(primary.baseline_y - 120.0) < 0.2
    assert abs(primary.line_height - 1.19) <= 0.05


# 验证样式回填逻辑在行距紧密时忽略上一行字符下延部干扰，并修复历史损坏的 baseline_y、丢失的缩进与行高数据
def test_backfill_ignores_adjacent_row_descender_and_heals_merged_text_indent(tmp_path: Path):
    from app.resume.extractor import backfill_pdf_block_styles
    from app.resume.schemas import OriginalBlock, OriginalLayoutDocument, OriginalPage
    from app.resume.service import _compute_dominant_style_and_line_height

    pdf_path = tmp_path / "tight_rows.pdf"
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    # Row 1 at x=51.0, baseline=369.29 (tall helv 12pt whose bbox bottom slightly grazes row 2 top)
    page.insert_text((51.0, 369.29), "4. DFA auth framework and module encapsulation", fontsize=12)
    # Row 2 starts right below row 1 at x=26.04, baseline=383.45 (pitch = 14.16pt -> 1.18)
    page.insert_text((26.04, 383.45), "eliminated duplicated validation code.", fontsize=12)
    doc.save(pdf_path)
    doc.close()

    _, extracted = extract_pdf_document(pdf_path, tmp_path / "assets")
    raw_b1, raw_b2 = extracted.pages[0].blocks[0], extracted.pages[0].blocks[1]

    # Case A: Simulate legacy corrupted baseline bleed (row 2 got row 1's baseline_y <= row 2 y)
    corrupted = extracted.model_copy(deep=True)
    corrupted.pages[0].blocks[1].baseline_y = raw_b1.baseline_y  # <= raw_b2.y!
    assert backfill_pdf_block_styles(pdf_path, corrupted) is True
    healed_b2 = corrupted.pages[0].blocks[1]
    assert healed_b2.baseline_y > healed_b2.y
    assert abs(healed_b2.baseline_y - 383.45) < 0.5

    # Merging freshly backfilled blocks preserves first-line indent 24.96 and baseline pitch ~1.18
    dom = _compute_dominant_style_and_line_height(corrupted.pages[0].blocks)
    dom_lh, dom_base, dom_indent = dom[7], dom[8], dom[9]
    assert abs(dom_indent - 24.96) < 0.3
    assert abs(dom_base - 369.29) < 0.5
    assert abs(dom_lh - 1.18) <= 0.05

    # Case B: Simulate already-saved merged block with lost text_indent=0.0 & original_snapshot["x"]=51.0
    merged_broken = OriginalLayoutDocument(
        source_type="pdf",
        pages=[
            OriginalPage(
                page_index=0,
                width=595,
                height=842,
                blocks=[
                    OriginalBlock(
                        block_id=raw_b1.block_id,
                        text="4. Updated line 1\nUpdated line 2.",
                        original_text=raw_b1.text,
                        x=round(min(raw_b1.x, raw_b2.x), 2),
                        y=round(min(raw_b1.y, raw_b2.y), 2),
                        width=520.0,
                        height=round(raw_b2.y + raw_b2.height - raw_b1.y, 2),
                        font_size=12.0,
                        font_family=raw_b1.font_family,
                        raw_font_name=raw_b1.raw_font_name,
                        latin_font_name=raw_b1.latin_font_name,
                        color=raw_b1.color,
                        bold=False,
                        italic=False,
                        line_height=1.34,
                        baseline_y=raw_b1.baseline_y,
                        text_indent=0.0,
                        edited=True,
                        single_line=False,
                        merged_block_ids=[raw_b2.block_id],
                        original_snapshot={"x": raw_b1.x, "y": raw_b1.y, "width": raw_b1.width, "height": raw_b1.height},
                    ),
                    OriginalBlock(
                        block_id=raw_b2.block_id,
                        text="",
                        original_text=raw_b2.text,
                        x=raw_b2.x,
                        y=raw_b2.y,
                        width=raw_b2.width,
                        height=raw_b2.height,
                        edited=True,
                        hidden=True,
                    ),
                ],
            )
        ],
    )
    assert backfill_pdf_block_styles(pdf_path, merged_broken) is True
    healed_merged = merged_broken.pages[0].blocks[0]
    assert abs(healed_merged.text_indent - 24.96) < 0.3
    assert abs(healed_merged.line_height - 1.18) <= 0.05
