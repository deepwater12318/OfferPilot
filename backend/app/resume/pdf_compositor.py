"""PDF 局部矢量擦除与原生重绘合成引擎。

在保留原始 PDF 矢量文本、图片、表格线与背景色的前提下，仅对被用户编辑或隐藏的块执行局部编辑：
1. 局部矢量擦除：通过 `add_redact_annot(..., fill=None)` + `PDF_REDACT_IMAGE_NONE` / `PDF_REDACT_LINE_ART_NONE`
   精准抹除旧文字对象，绝不破坏背景图片与矢量分隔线；
2. 字体与伪粗体匹配：优先匹配 Windows 系统本地矢量字体，对宋体/楷体等无原生 Bold 字重的字体采用 `x + 0.22pt`
   微移重绘模拟伪粗体（Synthetic Bold）；
3. 中英混排与防撞排版：按字符脚本（ASCII vs CJK）逐段切换字体度量，并通过同行邻块扫描计算防撞宽度，
   保证改写后既能充分利用行末空白，又不会覆盖右侧日期/标签等邻接元素。
"""

from functools import lru_cache
import os
from pathlib import Path
import re
import pymupdf as fitz

from app.resume.schemas import OriginalBlock, OriginalLayoutDocument, OriginalPage

# 词元切分正则：将连续英文/数字/符号（如 URL、邮箱、版本号）视为不可拆分整体，避免单词中途折行
_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9._/@+#%-]+|\s+|.")


def _fonts_dir() -> Path:
    """获取 Windows 系统字体目录路径。"""
    windir = os.environ.get("WINDIR", r"C:\Windows")
    return Path(windir) / "Fonts"


def _clean_font_token(font_name: str) -> str:
    """提取首字体族名并剥离 PDF 子集前缀（如 `ABCDEF+SimSun` -> `SimSun`）。"""
    first = (font_name or "").split(",")[0].strip().strip('"').strip("'")
    return first.split("+")[-1].strip()


def _pick_first_existing(candidates: list[str]) -> Path | None:
    """按优先级在系统字体目录中查找第一个实际存在的字体文件。"""
    fdir = _fonts_dir()
    if not fdir.exists():
        return None
    for fname in candidates:
        p = fdir / fname
        if p.exists():
            return p
    return None


@lru_cache(maxsize=64)
def _resolve_font_path(font_name: str, bold: bool = False, italic: bool = False) -> tuple[str, bool]:
    """将字体名称映射为系统字体文件路径或 MuPDF 内置字体名，返回 `(字体标识, 是否需要伪粗体微移)`。"""
    low = _clean_font_token(font_name).lower()

    if any(k in low for k in ("fangsong", "stfangsong", "仿宋")):
        p = _pick_first_existing(["simfang.ttf", "STFANGSO.TTF"])
        if p:
            return str(p), bold
    if any(k in low for k in ("kaiti", "stkaiti", "kai", "楷体")):
        p = _pick_first_existing(["simkai.ttf", "STKAITI.TTF"])
        if p:
            return str(p), bold
    if any(k in low for k in ("stsong",)):
        p = _pick_first_existing(["STSONG.TTF", "simsun.ttc"])
        if p:
            return str(p), bold
    if any(k in low for k in ("simsun", "nsimsun", "songti", "song", "宋体")):
        p = _pick_first_existing(["simsun.ttc", "STSONG.TTF"])
        if p:
            return str(p), bold
    if any(k in low for k in ("dengxian", "等线")):
        cand = ["Dengb.ttf", "Deng.ttf"] if bold else ["Deng.ttf"]
        p = _pick_first_existing(cand)
        if p:
            return str(p), (bold and p.name.lower() == "deng.ttf")
    if any(k in low for k in ("yahei", "msyh", "微软雅黑")):
        cand = ["msyhbd.ttc", "msyh.ttc"] if bold else ["msyh.ttc"]
        p = _pick_first_existing(cand)
        if p:
            return str(p), (bold and p.name.lower() == "msyh.ttc")
    if any(k in low for k in ("simhei", "stheiti", "heiti", "hei", "黑体")):
        p = _pick_first_existing(["simhei.ttf", "msyhbd.ttc"])
        if p:
            return str(p), bold
    if "calibri" in low:
        if bold and italic:
            cand = ["calibriz.ttf", "calibrib.ttf", "calibri.ttf"]
        elif bold:
            cand = ["calibrib.ttf", "calibri.ttf"]
        elif italic:
            cand = ["calibrii.ttf", "calibri.ttf"]
        else:
            cand = ["calibri.ttf"]
        p = _pick_first_existing(cand)
        if p:
            return str(p), (bold and "b" not in p.stem.lower() and "z" not in p.stem.lower())
    if any(k in low for k in ("times", "georgia", "cambria", "serif")):
        if bold and italic:
            cand = ["timesbi.ttf", "timesbd.ttf", "times.ttf"]
        elif bold:
            cand = ["timesbd.ttf", "times.ttf"]
        elif italic:
            cand = ["timesi.ttf", "times.ttf"]
        else:
            cand = ["times.ttf"]
        p = _pick_first_existing(cand)
        if p:
            return str(p), (bold and "bd" not in p.stem.lower() and "bi" not in p.stem.lower())
    if any(k in low for k in ("consolas", "courier", "mono", "jetbrains", "fira")):
        cand = ["consolab.ttf", "consola.ttf", "courbd.ttf", "cour.ttf"] if bold else ["consola.ttf", "cour.ttf"]
        p = _pick_first_existing(cand)
        if p:
            return str(p), (bold and not p.stem.lower().endswith(("b", "bd")))
        return ("cobo" if bold else "cour"), False
    if any(k in low for k in ("arial", "helvetica", "segoe")):
        if bold and italic:
            cand = ["arialbi.ttf", "arialbd.ttf", "arial.ttf"]
        elif bold:
            cand = ["arialbd.ttf", "arial.ttf"]
        elif italic:
            cand = ["ariali.ttf", "arial.ttf"]
        else:
            cand = ["arial.ttf"]
        p = _pick_first_existing(cand)
        if p:
            return str(p), (bold and "bd" not in p.stem.lower() and "bi" not in p.stem.lower())
        return ("hebo" if bold else "helv"), False

    # 兜底策略：Windows 下优先微软雅黑/宋体，否则退回 MuPDF 内置简体中文字体 china-s
    p = _pick_first_existing(["msyh.ttc", "simsun.ttc"])
    if p:
        return str(p), bold
    return "china-s", bold


@lru_cache(maxsize=64)
def _load_fitz_font(font_spec: str) -> fitz.Font:
    """加载并缓存 PyMuPDF Font 对象（避免在多块渲染时重复解析字体文件）。"""
    path = Path(font_spec)
    if path.exists():
        return fitz.Font(fontfile=str(path))
    return fitz.Font(font_spec)


def resolve_fitz_font(font_name: str, *, bold: bool = False, italic: bool = False) -> fitz.Font:
    """对外统一接口：解析字体名并返回可用的 `fitz.Font` 实例。"""
    spec, _ = _resolve_font_path(font_name, bold=bold, italic=italic)
    return _load_fitz_font(spec)


def needs_synthetic_bold(font_name: str, *, bold: bool = False, italic: bool = False) -> bool:
    """判断指定字体在加粗时是否缺少原生 Bold 字重文件，需启用伪粗体微移重绘。"""
    if not bold:
        return False
    _, synthetic = _resolve_font_path(font_name, bold=bold, italic=italic)
    return synthetic


def _hex_to_rgb01(color: str) -> tuple[float, float, float]:
    """将 `#RRGGBB` 或 `#RGB` 十六进制颜色转为 PyMuPDF 所需的 0~1 浮点 RGB 元组。"""
    s = (color or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        return (15 / 255.0, 23 / 255.0, 42 / 255.0)
    try:
        r = int(s[0:2], 16) / 255.0
        g = int(s[2:4], 16) / 255.0
        b = int(s[4:6], 16) / 255.0
        return (r, g, b)
    except ValueError:
        return (15 / 255.0, 23 / 255.0, 42 / 255.0)


def _split_script_runs(
    text: str, cjk_font: fitz.Font, latin_font: fitz.Font, fallback_cjk: fitz.Font
) -> list[tuple[str, fitz.Font]]:
    """按字符脚本与字形可用性拆分中英混排片段，合并相邻同字体字符以减少 TextWriter 追加次数。"""
    runs: list[tuple[str, fitz.Font]] = []
    for ch in text:
        if ord(ch) < 128 and latin_font.has_glyph(ord(ch)):
            chosen = latin_font
        elif cjk_font.has_glyph(ord(ch)):
            chosen = cjk_font
        elif latin_font.has_glyph(ord(ch)):
            chosen = latin_font
        else:
            chosen = fallback_cjk
        if runs and runs[-1][1] is chosen:
            runs[-1] = (runs[-1][0] + ch, chosen)
        else:
            runs.append((ch, chosen))
    return runs


def _measure_text_width(
    text: str, cjk_font: fitz.Font, latin_font: fitz.Font, fallback_cjk: fitz.Font, font_size: float
) -> float:
    """精确累加混排各分段字体的排版宽度（单位：pt）。"""
    total = 0.0
    for segment, font in _split_script_runs(text, cjk_font, latin_font, fallback_cjk):
        total += float(font.text_length(segment, fontsize=font_size))
    return total


def _wrap_block_lines(
    text: str,
    cjk_font: fitz.Font,
    latin_font: fitz.Font,
    font_size: float,
    max_width: float,
    first_line_indent: float = 0.0,
) -> list[str]:
    """按最大允许宽度对块文本进行自动折行，保留显式换行、英文完整单词边界及首行缩进。"""
    fallback_cjk = _load_fitz_font("china-s")
    paragraphs = text.replace("\r\n", "\n").split("\n")
    visual_lines: list[str] = []

    for para in paragraphs:
        if not para:
            visual_lines.append("")
            continue
        tokens = _TOKEN_PATTERN.findall(para)
        current = ""
        for tok in tokens:
            is_first_line = len(visual_lines) == 0
            # 首行可用宽度需扣除段落首行缩进，且兜底至少保留 2 倍字号宽度防死循环
            avail_w = max(
                max_width - (first_line_indent if is_first_line else 0.0),
                font_size * 2.0,
            )
            candidate = current + tok
            if not current or _measure_text_width(candidate, cjk_font, latin_font, fallback_cjk, font_size) <= avail_w:
                if current or not tok.isspace():
                    current = candidate
                continue

            if current:
                visual_lines.append(current.rstrip())
                current = ""

            if tok.isspace():
                continue

            # 来到新行行首：若单个超长英文词元/URL 本身超出行宽，则按字符强制折断
            next_avail_w = max(
                max_width - (first_line_indent if len(visual_lines) == 0 else 0.0),
                font_size * 2.0,
            )
            if _measure_text_width(tok, cjk_font, latin_font, fallback_cjk, font_size) <= next_avail_w:
                current = tok
            else:
                for ch in tok:
                    if current and _measure_text_width(
                        current + ch, cjk_font, latin_font, fallback_cjk, font_size
                    ) > max(max_width - (first_line_indent if len(visual_lines) == 0 else 0.0), font_size * 2.0):
                        visual_lines.append(current)
                        current = ch
                    else:
                        current += ch
        if current:
            visual_lines.append(current.rstrip())
        elif para and not visual_lines:
            visual_lines.append("")

    return visual_lines or [""]


def _compute_pdf_render_width(page: OriginalPage, block: OriginalBlock) -> float:
    """防撞宽度计算：扫描同一水平行右侧最近的未隐藏邻块，为其留出 4pt 安全间距。

    - 若该块是单行元素，允许最多向右延展 `max(font_size * 1.5, 16pt)` 以容纳微调增字；
    - 若为多行/框选块，仅给予 `max(font_size * 0.8, 8pt)` 的轻微余量以防行尾字体差异造成意外换行。
    """
    nearest_right_x: float | None = None
    b_top = block.y
    b_bottom = block.y + block.height
    for other in page.blocks:
        if other.block_id == block.block_id or other.hidden:
            continue
        # 垂直区间未重叠超过 1pt 的块属于不同行，不构成横向碰撞
        if min(b_bottom, other.y + other.height) <= max(b_top, other.y) + 1.0:
            continue
        if other.x >= block.x + block.width - 2.0:
            if nearest_right_x is None or other.x < nearest_right_x:
                nearest_right_x = other.x

    max_allowed = (
        nearest_right_x - block.x - 4.0
        if nearest_right_x is not None
        else page.width - block.x - 16.0
    )
    max_allowed = max(block.width, max_allowed)
    if not block.single_line or "\n" in block.text:
        return round(min(max_allowed, block.width + max(block.font_size * 0.8, 8.0)), 2)
    desired = block.width + max(block.font_size * 1.5, 16.0)
    return round(min(max_allowed, desired), 2)


def _redact_rect_for_block(b: OriginalBlock) -> fitz.Rect:
    """获取块在原 PDF 中需要擦除的矩形：优先读取 `original_snapshot` 原始坐标，防止被合并/改坐标后漏擦旧字。"""
    snap = b.original_snapshot if isinstance(b.original_snapshot, dict) else None
    rx = float(snap["x"]) if snap and "x" in snap else b.x
    ry = float(snap["y"]) if snap and "y" in snap else b.y
    rw = float(snap["width"]) if snap and "width" in snap else b.width
    rh = float(snap["height"]) if snap and "height" in snap else b.height
    # 左右各微扩 0.5pt，避免抗锯齿边缘字形残留
    return fitz.Rect(rx - 0.5, ry, rx + rw + 0.5, ry + rh)


def _compose_page_edits(pdf_page: fitz.Page, page_model: OriginalPage) -> None:
    """对单个 PDF 页面执行局部矢量擦除与新文本重绘。"""
    dirty_blocks = [b for b in page_model.blocks if b.edited or b.hidden]
    if not dirty_blocks:
        return

    # 第 1 步：批量标记所有脏块（已编辑/已隐藏）的原始区域并执行透明矢量擦除
    # 关键参数：fill=None 不填充白块，IMAGE_NONE/LINE_ART_NONE 保留底层头像、底纹色块和表格横线
    for b in dirty_blocks:
        pdf_page.add_redact_annot(_redact_rect_for_block(b), fill=None)
    pdf_page.apply_redactions(
        images=fitz.PDF_REDACT_IMAGE_NONE,
        graphics=fitz.PDF_REDACT_LINE_ART_NONE,
    )

    # 第 2 步：对未隐藏的已编辑块，使用与原版一致的字体、基线、行距及颜色重绘矢量文字
    fallback_cjk = _load_fitz_font("china-s")
    for b in dirty_blocks:
        if b.hidden or not b.edited:
            continue
        cjk_name = b.raw_font_name or b.font_family
        latin_name = b.latin_font_name or cjk_name
        cjk_font = resolve_fitz_font(cjk_name, bold=b.bold, italic=b.italic)
        latin_font = resolve_fitz_font(latin_name, bold=b.bold, italic=b.italic)
        synth_bold = needs_synthetic_bold(cjk_name, bold=b.bold, italic=b.italic)

        render_width = _compute_pdf_render_width(page_model, b)
        first_indent = b.text_indent if b.text_indent > 0 else 0.0
        lines = _wrap_block_lines(
            b.text,
            cjk_font=cjk_font,
            latin_font=latin_font,
            font_size=b.font_size,
            max_width=render_width,
            first_line_indent=first_indent,
        )

        # 基线优先使用从 PDF 抽取的精确 baseline_y，缺失时按顶部 + 0.85 倍字号估算
        y_base0 = b.baseline_y if b.baseline_y > 0 else round(b.y + b.font_size * 0.85, 2)
        lh = b.line_height if b.line_height > 0 else (1.05 if b.single_line else 1.2)
        row_step = b.font_size * lh

        rgb = _hex_to_rgb01(b.color)
        tw = fitz.TextWriter(pdf_page.rect, color=rgb)
        for line_idx, line_text in enumerate(lines):
            if not line_text:
                continue
            cur_x = b.x + (first_indent if line_idx == 0 else 0.0)
            cur_y = y_base0 + line_idx * row_step
            for segment, font in _split_script_runs(line_text, cjk_font, latin_font, fallback_cjk):
                _, last_pt = tw.append((cur_x, cur_y), segment, font=font, fontsize=b.font_size)
                cur_x = float(last_pt.x)

        tw.write_text(pdf_page)
        # 伪粗体微移：若字体无原生 Bold 变体，在水平偏移 +0.22pt 处叠加绘制第二遍以模拟加粗效果
        if synth_bold:
            tw_bold = fitz.TextWriter(pdf_page.rect, color=rgb)
            for line_idx, line_text in enumerate(lines):
                if not line_text:
                    continue
                cur_x = b.x + (first_indent if line_idx == 0 else 0.0) + 0.22
                cur_y = y_base0 + line_idx * row_step
                for segment, font in _split_script_runs(line_text, cjk_font, latin_font, fallback_cjk):
                    _, last_pt = tw_bold.append((cur_x, cur_y), segment, font=font, fontsize=b.font_size)
                    cur_x = float(last_pt.x)
            tw_bold.write_text(pdf_page)


def compose_edited_pdf_bytes(src_pdf: Path, layout: OriginalLayoutDocument) -> bytes:
    """在源 PDF 内存副本上应用所有已编辑/隐藏块的矢量修改，返回压缩后的完整 PDF 字节流。"""
    doc = fitz.open(src_pdf)
    try:
        for page_model in layout.pages:
            if 0 <= page_model.page_index < len(doc):
                _compose_page_edits(doc[page_model.page_index], page_model)
        # garbage=3 清理被擦除字形/对象的冗余引用并压缩流
        return doc.tobytes(deflate=True, garbage=3)
    finally:
        doc.close()


def render_composed_pdf_page_png(
    src_pdf: Path, layout: OriginalLayoutDocument, page_index: int, out_path: Path
) -> bool:
    """将单个合成后的 PDF 页面以 2x DPI 栅格化保存为 PNG（供工作台实时预览）。"""
    if page_index < 0 or not src_pdf.exists():
        return False
    doc = fitz.open(src_pdf)
    try:
        if page_index >= len(doc):
            return False
        page_model = next((p for p in layout.pages if p.page_index == page_index), None)
        pdf_page = doc[page_index]
        if page_model is not None:
            _compose_page_edits(pdf_page, page_model)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        pix = pdf_page.get_pixmap(matrix=fitz.Matrix(2, 2))
        pix.save(out_path)
        return True
    finally:
        doc.close()


def render_composed_pdf_full_png(
    src_pdf: Path, layout: OriginalLayoutDocument, out_path: Path
) -> None:
    """将合成后的全部 PDF 页面以 2x DPI 纵向拼接为一张完整长图 PNG 导出。"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(src_pdf)
    page_pixmaps: list[fitz.Pixmap] = []
    try:
        page_map = {p.page_index: p for p in layout.pages}
        for idx in range(len(doc)):
            pdf_page = doc[idx]
            if idx in page_map:
                _compose_page_edits(pdf_page, page_map[idx])
            page_pixmaps.append(pdf_page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False))
    finally:
        doc.close()

    if not page_pixmaps:
        return
    if len(page_pixmaps) == 1:
        page_pixmaps[0].save(out_path)
        return

    max_w = max(pm.width for pm in page_pixmaps)
    total_h = sum(pm.height for pm in page_pixmaps)
    stitched = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, max_w, total_h), False)
    # 预先填充白色背景，防止不同页宽时边缘出现黑色未初始化像素
    stitched.set_rect(stitched.irect, (255, 255, 255))
    cur_y = 0
    for pm in page_pixmaps:
        pm.set_origin(0, cur_y)
        stitched.copy(pm, pm.irect)
        cur_y += pm.height
    stitched.save(out_path)
