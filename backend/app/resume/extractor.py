from pathlib import Path
import docx
import pymupdf as fitz

from app.resume.docx_writer import select_anchor_run_index
from app.resume.schemas import OriginalBlock, OriginalLayoutDocument, OriginalPage


def _int_color_to_hex(color_int: int) -> str:
    r = (color_int >> 16) & 0xFF
    g = (color_int >> 8) & 0xFF
    b = color_int & 0xFF
    return f"#{r:02x}{g:02x}{b:02x}"


def _extract_para_style(para, default_font_size: float = 11.0) -> tuple[float, bool, str]:
    font_size = default_font_size
    bold = False
    color = "#0f172a"
    runs = para.runs
    anchor_idx = select_anchor_run_index(para)
    if anchor_idx is not None:
        anchor = runs[anchor_idx]
        if anchor.font.size is not None:
            font_size = round(float(anchor.font.size.pt), 1)
        bold = bool(anchor.bold)
        if anchor.font.color and anchor.font.color.rgb:
            color = f"#{anchor.font.color.rgb}"
    return font_size, bold, color


def extract_pdf_document(pdf_path: Path, assets_dir: Path) -> tuple[str, OriginalLayoutDocument]:
    assets_dir.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(pdf_path)
    pages_out: list[OriginalPage] = []
    all_lines: list[str] = []

    try:
        for p_idx, page in enumerate(doc):
            raw_dict = page.get_text("dict")
            blocks_out: list[OriginalBlock] = []

            # Render clean background by redacting text transparently on an in-memory clone
            clean_doc = fitz.open()
            try:
                clean_doc.insert_pdf(doc, from_page=p_idx, to_page=p_idx)
                clean_page = clean_doc[0]

                b_seq = 0
                for blk in raw_dict.get("blocks", []):
                    if blk.get("type") != 0:
                        continue
                    lines_text: list[str] = []
                    first_size = 11.0
                    first_color = "#0f172a"
                    is_bold = False
                    seen_span = False
                    for line in blk.get("lines", []):
                        span_texts = []
                        for span in line.get("spans", []):
                            txt = span.get("text", "")
                            if txt.strip() and not seen_span:
                                first_size = float(span.get("size", 11.0))
                                first_color = _int_color_to_hex(int(span.get("color", 0)))
                                flags = int(span.get("flags", 0))
                                font_name = str(span.get("font", "")).lower()
                                is_bold = bool(flags & 16) or ("bold" in font_name)
                                seen_span = True
                            span_texts.append(txt)
                        joined = "".join(span_texts).strip()
                        if joined:
                            lines_text.append(joined)
                    block_text = "\n".join(lines_text).strip()
                    if not block_text:
                        continue

                    x0, y0, x1, y1 = blk["bbox"]
                    rect = fitz.Rect(x0, y0, x1, y1)
                    clean_page.add_redact_annot(rect, fill=None)
                    blocks_out.append(
                        OriginalBlock(
                            block_id=f"pdf_p{p_idx}_b{b_seq}",
                            text=block_text,
                            x=round(float(x0), 2),
                            y=round(float(y0), 2),
                            width=round(float(x1 - x0), 2),
                            height=round(float(y1 - y0), 2),
                            font_size=round(first_size, 1),
                            color=first_color,
                            bold=is_bold,
                        )
                    )
                    all_lines.append(block_text)
                    b_seq += 1

                clean_page.apply_redactions(
                    images=fitz.PDF_REDACT_IMAGE_NONE,
                    graphics=fitz.PDF_REDACT_LINE_ART_NONE,
                )
                bg_name = f"page_{p_idx}.png"
                pix = clean_page.get_pixmap(matrix=fitz.Matrix(2, 2))
                pix.save(assets_dir / bg_name)
            finally:
                clean_doc.close()

            pages_out.append(
                OriginalPage(
                    page_index=p_idx,
                    width=round(float(page.rect.width), 2),
                    height=round(float(page.rect.height), 2),
                    background_image=bg_name,
                    blocks=blocks_out,
                )
            )
    finally:
        doc.close()

    return "\n".join(all_lines), OriginalLayoutDocument(source_type="pdf", pages=pages_out)


def extract_docx_document(docx_path: Path) -> tuple[str, OriginalLayoutDocument]:
    document = docx.Document(docx_path)
    blocks: list[OriginalBlock] = []
    all_lines: list[str] = []

    for idx, para in enumerate(document.paragraphs):
        text = para.text.strip()
        if not text:
            continue
        font_size, bold, color = _extract_para_style(para, default_font_size=11.0)
        blocks.append(
            OriginalBlock(
                block_id=f"docx_p{idx}",
                text=text,
                font_size=font_size,
                bold=bold,
                color=color,
                docx_locator=f"p:{idx}",
            )
        )
        all_lines.append(text)

    for t_idx, table in enumerate(document.tables):
        for r_idx, row in enumerate(table.rows):
            for c_idx, cell in enumerate(row.cells):
                for p_idx, para in enumerate(cell.paragraphs):
                    text = para.text.strip()
                    if not text:
                        continue
                    font_size, bold, color = _extract_para_style(para, default_font_size=10.5)
                    blocks.append(
                        OriginalBlock(
                            block_id=f"docx_t{t_idx}_r{r_idx}_c{c_idx}_p{p_idx}",
                            text=text,
                            font_size=font_size,
                            bold=bold,
                            color=color,
                            docx_locator=f"t:{t_idx}:{r_idx}:{c_idx}:{p_idx}",
                        )
                    )
                    all_lines.append(text)

    page = OriginalPage(page_index=0, blocks=blocks)
    return "\n".join(all_lines), OriginalLayoutDocument(source_type="docx", pages=[page])
