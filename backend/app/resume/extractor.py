"""PDF / DOCX 原样式版面提取与历史样式回填模块。

负责把用户上传的原始简历拆解为供后续结构化解析的纯文本，以及供原样式画布使用的坐标级版面树：
1. PDF 提取（`extract_pdf_document`）：
   - 同时生成 `orig_page_X.png`（100% 原始像素图）与 `page_X.png`（仅抹除文本、保留图片与矢量线条的干净底图）；
   - 将同一行内水平跨度过大的分段（如左对齐公司名与右对齐时间）拆分为独立 `OriginalBlock`；
   - 提取精确的字号、颜色、粗斜体、文字基线 `baseline_y`、行高及中英混排字体栈。
2. DOCX 提取（`extract_docx_document`）：遍历正文段落与表格单元格并生成带 `docx_locator` 的块。
3. 懒回填（`backfill_pdf_block_styles`）：兼容早期入库的老版本 PDF 记录，从源文件补齐缺失的字体/基线/缩进属性。
"""

from pathlib import Path
from statistics import median
import docx
import pymupdf as fitz

from app.resume.docx_writer import select_anchor_run_index
from app.resume.schemas import OriginalBlock, OriginalLayoutDocument, OriginalPage


def _int_color_to_hex(color_int: int) -> str:
    """将 PyMuPDF 返回的 24 位整型 RGB 颜色转为 `#rrggbb` 字符串。"""
    r = (color_int >> 16) & 0xFF
    g = (color_int >> 8) & 0xFF
    b = color_int & 0xFF
    return f"#{r:02x}{g:02x}{b:02x}"


def _clean_pdf_font_name(font_name: str) -> str:
    """剥离 PDF 内嵌字体的随机子集前缀（如 `BAAAAA+MicrosoftYaHei` -> `MicrosoftYaHei`）。"""
    return (font_name or "").split("+")[-1].strip()


def _detect_font_weight_flags(raw_font_name: str, flags: int) -> tuple[bool, bool]:
    """结合 PyMuPDF 字体标志位（bit 4 粗体、bit 1 斜体）与字体名关键词综合判定粗斜体。"""
    low = _clean_pdf_font_name(raw_font_name).lower()
    is_bold = bool(flags & 16) or any(
        k in low for k in ("bold", "heavy", "semibold", "demi", "black", "-bd")
    )
    is_italic = bool(flags & 2) or ("italic" in low) or ("oblique" in low)
    return is_bold, is_italic


def _is_latin_only_text(text: str) -> bool:
    """判断非空文本是否全部由 ASCII 字符组成（用于区分中英混排中的西文字体）。"""
    stripped = (text or "").strip()
    return bool(stripped) and all(ord(ch) < 128 for ch in stripped)


def _is_cjk_font_name(font_name: str) -> bool:
    """判断字体名是否属于常见中文字体家族。"""
    low = _clean_pdf_font_name(font_name).lower()
    return any(
        k in low
        for k in (
            "fangsong",
            "kaiti",
            "kai",
            "simsun",
            "nsimsun",
            "stsong",
            "song",
            "yahei",
            "msyh",
            "dengxian",
            "simhei",
            "heiti",
            "hei",
            "pingfang",
            "sourcehan",
            "notosans",
            "宋体",
            "黑体",
            "楷体",
            "仿宋",
            "微软雅黑",
            "等线",
            "思源",
        )
    )


def _split_csv_fonts(stack: str) -> list[str]:
    """将逗号分隔的 CSS 字体栈拆分为列表。"""
    return [part.strip() for part in stack.split(",") if part.strip()]


def _map_single_font_stack(font_name: str) -> list[str]:
    """将单个 PDF/DOCX 字体名映射为矢量安全的跨平台 CSS 字体回退栈。"""
    low = _clean_pdf_font_name(font_name).lower()
    if any(k in low for k in ("fangsong", "stfangsong", "仿宋")):
        return ['"FangSong"', '"STFangsong"', "serif"]
    if any(k in low for k in ("kaiti", "stkaiti", "kai", "楷体")):
        return ['"KaiTi"', '"Kaiti SC"', '"STKaiti"', "serif"]
    if any(k in low for k in ("simsun", "nsimsun", "stsong", "songti", "song", "宋体")):
        # 在 CSS 中把矢量 STSong 排在 SimSun 前面，防止 Chrome/DirectWrite 在 10~13pt 下把宋体渲染成 1-bit 点阵锯齿字
        return ['"STSong"', '"华文宋体"', '"Songti SC"', '"SimSun"', "serif"]
    if any(k in low for k in ("yahei", "msyh", "微软雅黑")):
        return ['"Microsoft YaHei"', '"PingFang SC"', "sans-serif"]
    if any(k in low for k in ("dengxian", "等线")):
        return ['"DengXian"', '"Microsoft YaHei"', "sans-serif"]
    if any(k in low for k in ("simhei", "stheiti", "heiti", "hei", "黑体")):
        return ['"SimHei"', '"Heiti SC"', '"Microsoft YaHei"', "sans-serif"]
    if any(k in low for k in ("pingfang", "sourcehan", "notosans", "思源", "alibaba")):
        return ['"PingFang SC"', '"Source Han Sans SC"', '"Noto Sans SC"', '"Microsoft YaHei"', "sans-serif"]
    if "calibri" in low:
        return ['"Calibri"', '"STSong"', '"Microsoft YaHei"', "sans-serif"]
    if any(k in low for k in ("times", "georgia", "cambria", "serif")):
        return ['"Times New Roman"', '"STSong"', "Georgia", "serif"]
    if any(k in low for k in ("consolas", "courier", "mono", "jetbrains", "fira")):
        return ['"Consolas"', '"Courier New"', "monospace"]
    if any(k in low for k in ("arial", "helvetica", "segoe")):
        return ['"Arial"', '"Segoe UI"', '"Microsoft YaHei"', "sans-serif"]
    return ['"Microsoft YaHei"', '"PingFang SC"', "-apple-system", "sans-serif"]


def _map_font_name_to_css(font_name: str, latin_font_name: str = "") -> str:
    """融合中文字体与西文字体映射出干净、跨平台的 CSS font-family 字符串。"""
    primary_list = _map_single_font_stack(font_name)
    latin_clean = _clean_pdf_font_name(latin_font_name)
    if latin_clean and latin_clean.lower() != _clean_pdf_font_name(font_name).lower():
        latin_list = _map_single_font_stack(latin_clean)
        # 将首选西文字体置于中文字体之前，并把通用族（serif/sans-serif/monospace）保持在末尾
        generic = primary_list[-1] if primary_list[-1] in ("serif", "sans-serif", "monospace") else "sans-serif"
        merged: list[str] = []
        for token in [latin_list[0], *primary_list[:-1]]:
            if token not in merged:
                merged.append(token)
        merged.append(generic)
        return ", ".join(merged)
    return ", ".join(primary_list)


def _extract_para_style(para, default_font_size: float = 11.0) -> tuple[float, bool, bool, str, str]:
    """从 DOCX 段落的锚点 Run 提取字号、粗体、斜体、颜色及映射后的 CSS 字体族。"""
    font_size = default_font_size
    bold = False
    italic = False
    color = "#0f172a"
    font_family = _map_font_name_to_css("")
    runs = para.runs
    anchor_idx = select_anchor_run_index(para)
    if anchor_idx is not None:
        anchor = runs[anchor_idx]
        if anchor.font.size is not None:
            font_size = round(float(anchor.font.size.pt), 1)
        bold = bool(anchor.bold)
        italic = bool(anchor.italic)
        if anchor.font.color and anchor.font.color.rgb:
            color = f"#{anchor.font.color.rgb}"
        if anchor.font.name:
            font_family = _map_font_name_to_css(anchor.font.name)
    return font_size, bold, italic, color, font_family


def _split_line_into_segments(line: dict) -> list[dict]:
    """当 PyMuPDF 文本行存在较大水平间距（如左对齐标题与右对齐时间）时，切分为独立的水平分段。"""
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
        # 间距超过 max(1.4 倍字号, 14pt) 即视为分栏/左右对齐间隔，拆分成不同可编辑块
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

        cjk_candidates = [s for _, s in group if not _is_latin_only_text(s.get("text", ""))]
        latin_candidates = [s for _, s in group if _is_latin_only_text(s.get("text", ""))]
        anchor_span = max(
            cjk_candidates or [s for _, s in group],
            key=lambda s: len(s.get("text", "").strip()),
        )
        latin_span = (
            max(latin_candidates, key=lambda s: len(s.get("text", "").strip()))
            if latin_candidates
            else None
        )
        font_size = round(float(anchor_span.get("size", 11.0)), 2)
        color = _int_color_to_hex(int(anchor_span.get("color", 0)))
        flags = int(anchor_span.get("flags", 0))
        raw_font = _clean_pdf_font_name(str(anchor_span.get("font", "")))
        latin_font = _clean_pdf_font_name(str(latin_span.get("font", ""))) if latin_span else ""
        is_bold, is_italic = _detect_font_weight_flags(raw_font, flags)
        origin = anchor_span.get("origin")
        baseline_y = (
            round(float(origin[1]), 2)
            if isinstance(origin, (tuple, list)) and len(origin) >= 2
            else round(y1 - font_size * 0.14, 2)
        )

        segments.append(
            {
                "text": seg_text,
                "x0": x0,
                "y0": y0,
                "x1": x1,
                "y1": y1,
                "font_size": font_size,
                "raw_font_name": raw_font,
                "latin_font_name": latin_font,
                "baseline_y": baseline_y,
                "color": color,
                "bold": is_bold,
                "italic": is_italic,
            }
        )
    return segments


def _order_segments_into_rows(segments: list[dict]) -> list[list[dict]]:
    """按垂直中心对齐把分段聚类为视觉水平行（从上到下），每行内部按 x 坐标从左到右排序。"""
    if not segments:
        return []
    sorted_segs = sorted(segments, key=lambda s: (s["y0"], s["x0"]))
    rows: list[list[dict]] = []
    row_meta: list[tuple[float, float]] = []  # (行平均垂直中点, 行内最小高度)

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
    """以 2x 分辨率渲染单页未经任何文本擦除的原版 PDF 图像（供工作台还原预览或老数据补齐）。"""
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
    """提取 PDF 全文纯文本与坐标级原样式版面树，同时落盘原图与透明擦字底图。"""
    assets_dir.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(pdf_path)
    pages_out: list[OriginalPage] = []
    all_lines: list[str] = []

    try:
        for p_idx, page in enumerate(doc):
            # 1. 渲染 100% 像素保真的原版 PDF 页面图像（不做任何擦除）
            orig_name = f"orig_page_{p_idx}.png"
            orig_pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
            orig_pix.save(assets_dir / orig_name)

            # 2. 提取并切分精准的文本行 / 水平分栏分段
            raw_dict = page.get_text("dict")
            raw_segments: list[dict] = []
            for blk in raw_dict.get("blocks", []):
                if blk.get("type") != 0:
                    continue
                for line in blk.get("lines", []):
                    raw_segments.extend(_split_line_into_segments(line))

            rows = _order_segments_into_rows(raw_segments)
            ordered_segments: list[dict] = []
            latin_weights: dict[str, int] = {}
            for row in rows:
                all_lines.append("  ".join(seg["text"] for seg in row))
                for seg in row:
                    lat = seg.get("latin_font_name") or (
                        seg["raw_font_name"] if _is_latin_only_text(seg["text"]) else ""
                    )
                    if lat:
                        latin_weights[lat] = latin_weights.get(lat, 0) + len(seg["text"])
                ordered_segments.extend(row)

            # 统计整页出现字符数最多的西文字体，作为纯中文块混入英文时的默认西文字体
            page_latin_font = (
                max(latin_weights.items(), key=lambda item: item[1])[0] if latin_weights else ""
            )

            blocks_out: list[OriginalBlock] = []

            # 3. 在内存克隆页上执行透明局部矢量擦除，生成仅保留背景图片/表格线条的干净底图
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
                    line_height = round(max(1.0, min(height / max(font_size, 1.0), 1.35)), 2)
                    raw_font_name = seg["raw_font_name"]
                    latin_font_name = seg["latin_font_name"] or (
                        page_latin_font if _is_cjk_font_name(raw_font_name) else raw_font_name
                    )
                    font_family = _map_font_name_to_css(raw_font_name, latin_font_name)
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
                            font_family=font_family,
                            raw_font_name=raw_font_name,
                            latin_font_name=latin_font_name,
                            color=seg["color"],
                            bold=seg["bold"],
                            italic=seg["italic"],
                            line_height=line_height,
                            baseline_y=seg["baseline_y"],
                        )
                    )

                # 仅删除文字内容，严禁删除底图与表格矢量线（IMAGE_NONE / LINE_ART_NONE）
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
    """提取 DOCX 正文段落与表格单元格文本，保留块级样式并写入 `docx_locator` 以便无损回写。"""
    document = docx.Document(docx_path)
    blocks: list[OriginalBlock] = []
    all_lines: list[str] = []

    for idx, para in enumerate(document.paragraphs):
        text = para.text.strip()
        if not text:
            continue
        font_size, bold, italic, color, font_family = _extract_para_style(para, default_font_size=11.0)
        blocks.append(
            OriginalBlock(
                block_id=f"docx_p{idx}",
                text=text,
                original_text=text,
                edited=False,
                hidden=False,
                single_line=("\n" not in text),
                font_size=font_size,
                font_family=font_family,
                bold=bold,
                italic=italic,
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
                    font_size, bold, italic, color, font_family = _extract_para_style(
                        para, default_font_size=10.5
                    )
                    blocks.append(
                        OriginalBlock(
                            block_id=f"docx_t{t_idx}_r{r_idx}_c{c_idx}_p{p_idx}",
                            text=text,
                            original_text=text,
                            edited=False,
                            hidden=False,
                            single_line=("\n" not in text),
                            font_size=font_size,
                            font_family=font_family,
                            bold=bold,
                            italic=italic,
                            color=color,
                            docx_locator=f"t:{t_idx}:{r_idx}:{c_idx}:{p_idx}",
                        )
                    )
                    all_lines.append(text)

    page = OriginalPage(page_index=0, blocks=blocks)
    return "\n".join(all_lines), OriginalLayoutDocument(source_type="docx", pages=[page])


def _block_needs_backfill(b: OriginalBlock) -> bool:
    """判断单个 PDF 块是否缺少字体栈、行高、基线或合并块首行缩进，需要执行懒回填。"""
    if b.hidden:
        return False
    if not b.raw_font_name or not b.font_family or b.line_height <= 0:
        return True
    if b.baseline_y <= b.y or b.baseline_y > b.y + b.height + 2.0:
        return True
    if (
        b.merged_block_ids
        and b.text_indent <= 0.0
        and isinstance(b.original_snapshot, dict)
        and float(b.original_snapshot.get("x", b.x)) - b.x >= 4.0
    ):
        return True
    return False


def backfill_pdf_block_styles(pdf_path: Path, layout: OriginalLayoutDocument) -> bool:
    """懒回填历史 PDF 版面块中缺失的原始字体名、西文字体、基线、CSS 字体栈、行高及首行缩进。

    返回 True 表示当前 `layout` 对象发生了就地修改，调用方需将其写回数据库。
    """
    if layout.source_type != "pdf" or not pdf_path.exists():
        return False

    needs_backfill = any(
        _block_needs_backfill(b)
        for p in layout.pages
        for b in p.blocks
    )
    if not needs_backfill:
        return False

    changed = False
    doc = fitz.open(pdf_path)
    try:
        for page_model in layout.pages:
            if page_model.page_index < 0 or page_model.page_index >= len(doc):
                continue
            pdf_page = doc[page_model.page_index]
            raw_dict = pdf_page.get_text("dict")
            spans: list[dict] = []
            latin_weights: dict[str, int] = {}
            for blk in raw_dict.get("blocks", []):
                if blk.get("type") != 0:
                    continue
                for line in blk.get("lines", []):
                    for span in line.get("spans", []):
                        txt = span.get("text", "")
                        if not txt.strip():
                            continue
                        bbox = span.get("bbox", (0, 0, 0, 0))
                        raw_font = _clean_pdf_font_name(str(span.get("font", "")))
                        flags = int(span.get("flags", 0))
                        is_bold, is_italic = _detect_font_weight_flags(raw_font, flags)
                        is_latin_only = _is_latin_only_text(txt)
                        origin = span.get("origin")
                        baseline_y = (
                            round(float(origin[1]), 2)
                            if isinstance(origin, (tuple, list)) and len(origin) >= 2
                            else round(float(bbox[3]) - float(span.get("size", 11.0)) * 0.14, 2)
                        )
                        if is_latin_only and raw_font:
                            latin_weights[raw_font] = latin_weights.get(raw_font, 0) + len(txt.strip())
                        spans.append(
                            {
                                "x0": float(bbox[0]),
                                "y0": float(bbox[1]),
                                "x1": float(bbox[2]),
                                "y1": float(bbox[3]),
                                "baseline_y": baseline_y,
                                "weight": len(txt.strip()),
                                "font_size": round(float(span.get("size", 11.0)), 2),
                                "raw_font_name": raw_font,
                                "is_latin_only": is_latin_only,
                                "color": _int_color_to_hex(int(span.get("color", 0))),
                                "bold": is_bold,
                                "italic": is_italic,
                            }
                        )

            page_latin_font = (
                max(latin_weights.items(), key=lambda item: item[1])[0] if latin_weights else ""
            )

            for b in page_model.blocks:
                if not _block_needs_backfill(b):
                    continue

                bx0, by0, bx1, by1 = b.x, b.y, b.x + b.width, b.y + b.height
                # 要求垂直重叠度 >= 较小高度的 35%，防止上下相邻行字母的升部/降部越界污染当前块样式
                overlapping = [
                    s
                    for s in spans
                    if min(bx1, s["x1"]) > max(bx0, s["x0"])
                    and (min(by1, s["y1"]) - max(by0, s["y0"]))
                    >= min(max(b.height, 1.0), max(s["y1"] - s["y0"], 1.0)) * 0.35
                ]
                if not overlapping:
                    overlapping = [
                        s
                        for s in spans
                        if min(bx1, s["x1"]) > max(bx0, s["x0"])
                        and min(by1, s["y1"]) > max(by0, s["y0"])
                    ]
                if not overlapping:
                    if not b.font_family:
                        b.font_family = _map_font_name_to_css("")
                        changed = True
                    if b.baseline_y <= b.y or b.baseline_y > b.y + b.height + 2.0:
                        b.baseline_y = round(b.y + min(b.height, b.font_size) * 0.85, 2)
                        changed = True
                    if b.line_height <= 0:
                        b.line_height = (
                            round(max(1.0, min(b.height / max(b.font_size, 1.0), 1.35)), 2)
                            if (b.single_line or b.height <= b.font_size * 1.85)
                            else 1.25
                        )
                        changed = True
                    continue

                cjk_spans = [s for s in overlapping if not s["is_latin_only"]]
                latin_spans = [s for s in overlapping if s["is_latin_only"]]

                style_weights: dict[tuple[str, float, str, bool, bool], int] = {}
                for s in cjk_spans or overlapping:
                    key = (s["raw_font_name"], s["font_size"], s["color"], s["bold"], s["italic"])
                    style_weights[key] = style_weights.get(key, 0) + s["weight"]

                dom_raw_font, dom_size, dom_color, dom_bold, dom_italic = max(
                    style_weights.items(), key=lambda item: item[1]
                )[0]

                if latin_spans:
                    lat_weights: dict[str, int] = {}
                    for s in latin_spans:
                        lat_weights[s["raw_font_name"]] = (
                            lat_weights.get(s["raw_font_name"], 0) + s["weight"]
                        )
                    dom_latin_font = max(lat_weights.items(), key=lambda item: item[1])[0]
                elif _is_cjk_font_name(dom_raw_font):
                    dom_latin_font = page_latin_font
                else:
                    dom_latin_font = dom_raw_font

                new_css_family = _map_font_name_to_css(dom_raw_font, dom_latin_font)

                if not b.raw_font_name:
                    b.raw_font_name = dom_raw_font
                    changed = True
                if not b.latin_font_name and dom_latin_font:
                    b.latin_font_name = dom_latin_font
                    changed = True
                if b.font_family != new_css_family:
                    b.font_family = new_css_family
                    changed = True
                if not b.italic and dom_italic:
                    b.italic = dom_italic
                    changed = True
                if not b.edited:
                    if b.bold != dom_bold:
                        b.bold = dom_bold
                        changed = True
                    if b.color != dom_color:
                        b.color = dom_color
                        changed = True
                    if abs(b.font_size - dom_size) > 0.01:
                        b.font_size = dom_size
                        changed = True

                # 按 baseline_y 聚簇重叠 span，精确还原首行基线与多行行距比例
                sorted_bases = sorted(s["baseline_y"] for s in overlapping)
                row_bases: list[float] = []
                tol = max(b.font_size * 0.45, 3.5)
                for base_val in sorted_bases:
                    if not row_bases or abs(base_val - row_bases[-1]) > tol:
                        row_bases.append(base_val)

                if (b.baseline_y <= b.y or b.baseline_y > b.y + b.height + 2.0) and row_bases:
                    b.baseline_y = row_bases[0]
                    changed = True

                deltas = (
                    [
                        row_bases[i + 1] - row_bases[i]
                        for i in range(len(row_bases) - 1)
                        if b.font_size * 0.9 <= (row_bases[i + 1] - row_bases[i]) <= b.font_size * 2.5
                    ]
                    if len(row_bases) >= 2
                    else []
                )

                # 自愈修复：早期版本合并后的多行块可能因旧回填逻辑丢失首行缩进，结合 original_snapshot.x 恢复
                if (
                    b.merged_block_ids
                    and b.text_indent <= 0.0
                    and isinstance(b.original_snapshot, dict)
                ):
                    snap_x = float(b.original_snapshot.get("x", b.x))
                    if snap_x - b.x >= 4.0:
                        b.text_indent = round(snap_x - b.x, 2)
                        if deltas:
                            pitch_ratio = median(deltas) / max(b.font_size, 1.0)
                            b.line_height = round(max(1.08, min(pitch_ratio, 1.8)), 2)
                        changed = True

                if b.line_height <= 0:
                    if deltas:
                        pitch_ratio = median(deltas) / max(b.font_size, 1.0)
                        b.line_height = round(max(1.08, min(pitch_ratio, 1.8)), 2)
                    elif len(row_bases) >= 2 or not (b.single_line or b.height <= b.font_size * 1.85):
                        b.line_height = 1.25
                    else:
                        b.line_height = round(max(1.0, min(b.height / max(b.font_size, 1.0), 1.35)), 2)
                    changed = True
    finally:
        doc.close()

    return changed
