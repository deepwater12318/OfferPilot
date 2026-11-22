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


def _split_line_into_segments(line: dict) -> list[dict]:
    """Split a PyMuPDF text line into horizontal segments when wide column gaps exist."""
    spans = line.get("spans", [])
    non_empty = [(idx, s) for idx, s in enumerate(spans) if s.get("text", "").strip()]
    if not non_empty:
        return []

    in_order = all(
        float(non_empty[i][1]["bbox"][0]) <= float(non_empty[i + 1][1]["bbox"][0]) + 0.5
        for i in range(len(non_empty) - 1)
    )
    if not in_order:
        non_empty.sort(key=lambda item: float(item[1]["bbox"][0]))

    groups: list[list[tuple[int, dict]]] = [[non_empty[0]]]
    for idx, span in non_empty[1:]:
        _, prev_span = groups[-1][-1]
        gap = float(span["bbox"][0]) - float(prev_span["bbox"][2])
        ref_size = max(float(prev_span.get("size", 11.0)), float(span.get("size", 11.0)))
        if gap > max(ref_size * 1.4, 14.0):
            groups.append([(idx, span)])
        else:
            groups[-1].append((idx, span))

    segments: list[dict] = []
    for group in groups:
        if in_order:
            start_i, end_i = group[0][0], group[-1][0]
            seg_text = "".join(spans[k].get("text", "") for k in range(start_i, end_i + 1)).strip()
        else:
            parts: list[str] = []
            for pos, (_, span) in enumerate(group):
                if pos > 0:
                    prev_span = group[pos - 1][1]
                    gap = float(span["bbox"][0]) - float(prev_span["bbox"][2])
                    ref_size = max(float(prev_span.get("size", 11.0)), float(span.get("size", 11.0)))
                    if gap > ref_size * 0.2:
                        parts.append(" ")
                parts.append(span.get("text", ""))
            seg_text = "".join(parts).strip()

        if not seg_text:
            continue

        x0 = min(float(s["bbox"][0]) for _, s in group)
        y0 = min(float(s["bbox"][1]) for _, s in group)
        x1 = max(float(s["bbox"][2]) for _, s in group)
        y1 = max(float(s["bbox"][3]) for _, s in group)

        anchor_span = max(
            (s for _, s in group),
            key=lambda s: len(s.get("text", "").strip()),
        )
        font_size = round(float(anchor_span.get("size", 11.0)), 1)
        color = _int_color_to_hex(int(anchor_span.get("color", 0)))
        flags = int(anchor_span.get("flags", 0))
        font_name = str(anchor_span.get("font", "")).lower()
        is_bold = bool(flags & 16) or ("bold" in font_name)

        segments.append(
            {
                "text": seg_text,
                "x0": x0,
                "y0": y0,
                "x1": x1,
                "y1": y1,
                "font_size": font_size,
                "color": color,
                "bold": is_bold,
            }
        )
    return segments


def _order_segments_into_rows(segments: list[dict]) -> list[list[dict]]:
    """Group segments into visual horizontal rows (top-to-bottom) and sort each row left-to-right."""
    if not segments:
        return []
    sorted_segs = sorted(segments, key=lambda s: (s["y0"], s["x0"]))
    rows: list[list[dict]] = []
    row_meta: list[tuple[float, float]] = []  # (avg_mid_y, min_height)

    for seg in sorted_segs:
        seg_h = max(seg["y1"] - seg["y0"], 1.0)
        seg_mid = (seg["y0"] + seg["y1"]) / 2.0
        if rows:
            prev_mid, prev_h = row_meta[-1]
            tol = max(min(seg_h, prev_h) * 0.5, 4.0)
            if abs(seg_mid - prev_mid) <= tol:
                rows[-1].append(seg)
                n = len(rows[-1])
                row_meta[-1] = ((prev_mid * (n - 1) + seg_mid) / n, min(prev_h, seg_h))
                continue
        rows.append([seg])
        row_meta.append((seg_mid, seg_h))

    for row in rows:
        row.sort(key=lambda s: s["x0"])
    return rows


def render_original_pdf_page_image(pdf_path: Path, page_index: int, out_path: Path) -> bool:
    """Render a single original PDF page at 2x resolution without any text redaction."""
    if page_index < 0 or not pdf_path.exists():
        return False
    doc = fitz.open(pdf_path)
    try:
        if page_index >= len(doc):
            return False
        out_path.parent.mkdir(parents=True, exist_ok=True)
        pix = doc[page_index].get_pixmap(matrix=fitz.Matrix(2, 2))
        pix.save(out_path)
        return True
    finally:
        doc.close()


def extract_pdf_document(pdf_path: Path, assets_dir: Path) -> tuple[str, OriginalLayoutDocument]:
    assets_dir.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(pdf_path)
    pages_out: list[OriginalPage] = []
    all_lines: list[str] = []

    try:
        for p_idx, page in enumerate(doc):
            # 1. Render 100% pixel-faithful original PDF page image (zero redaction)
            orig_name = f"orig_page_{p_idx}.png"
            orig_pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
            orig_pix.save(assets_dir / orig_name)

            # 2. Extract accurate line / horizontal-segment blocks
            raw_dict = page.get_text("dict")
            raw_segments: list[dict] = []
            for blk in raw_dict.get("blocks", []):
                if blk.get("type") != 0:
                    continue
                for line in blk.get("lines", []):
                    raw_segments.extend(_split_line_into_segments(line))

            rows = _order_segments_into_rows(raw_segments)
            ordered_segments: list[dict] = []
            for row in rows:
                all_lines.append("  ".join(seg["text"] for seg in row))
                ordered_segments.extend(row)

            blocks_out: list[OriginalBlock] = []

            # 3. Render clean background patch image by redacting text transparently on an in-memory clone
            clean_doc = fitz.open()
            try:
                clean_doc.insert_pdf(doc, from_page=p_idx, to_page=p_idx)
                clean_page = clean_doc[0]

                for b_seq, seg in enumerate(ordered_segments):
                    x0, y0, x1, y1 = seg["x0"], seg["y0"], seg["x1"], seg["y1"]
                    width = max(x1 - x0, 1.0)
                    height = max(y1 - y0, 1.0)
                    font_size = seg["font_size"]
                    text = seg["text"]
                    rect = fitz.Rect(x0, y0, x1, y1)
                    clean_page.add_redact_annot(rect, fill=None)
                    blocks_out.append(
                        OriginalBlock(
                            block_id=f"pdf_p{p_idx}_b{b_seq}",
                            text=text,
                            original_text=text,
                            edited=False,
                            hidden=False,
                            single_line=("\n" not in text and height <= font_size * 1.85),
                            x=round(x0, 2),
                            y=round(y0, 2),
                            width=round(width, 2),
                            height=round(height, 2),
                            font_size=font_size,
                            color=seg["color"],
                            bold=seg["bold"],
                        )
                    )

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
                    original_image=orig_name,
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
                original_text=text,
                edited=False,
                hidden=False,
                single_line=("\n" not in text),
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
                            original_text=text,
                            edited=False,
                            hidden=False,
                            single_line=("\n" not in text),
                            font_size=font_size,
                            bold=bold,
                            color=color,
                            docx_locator=f"t:{t_idx}:{r_idx}:{c_idx}:{p_idx}",
                        )
                    )
                    all_lines.append(text)

    page = OriginalPage(page_index=0, blocks=blocks)
    return "\n".join(all_lines), OriginalLayoutDocument(source_type="docx", pages=[page])
