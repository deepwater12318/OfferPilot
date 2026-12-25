"""简历 HTML/CSS 渲染模板引擎。

提供两类 HTML 渲染能力（供 Playwright 无头浏览器导出 PDF/PNG 或降级导出使用）：
1. `render_template_html`：将结构化简历渲染为 `minimal_dev`、`compact_single`、`dual_column_tech` 三套开发向简历模板；
2. `render_original_layout_html`：原样式降级 HTML 渲染（PDF 通过底图 + 已修改块切片覆盖层拼装，DOCX 按段落流式排版）。
"""

from html import escape
from pathlib import Path
import base64
import re

from app.resume.schemas import OriginalLayoutDocument, ResumeStructuredData

# 匹配 **关键词** 语法并转为 <strong> 标签
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")


def _render_rich_html(text: str, *, preserve_breaks: bool = True) -> str:
    """先做 HTML 转义防 XSS，再将 `**加粗**` 渲染为 `<strong>`（可选保留换行 `<br/>`）。"""
    safe = escape(text)
    safe = _BOLD_RE.sub(r"<strong>\1</strong>", safe)
    if preserve_breaks:
        safe = safe.replace("\r\n", "\n").replace("\n", "<br/>")
    return safe


# 三套内置结构化模板的视觉主题配置（强调色、页面内边距、基础字号）
_TEMPLATE_CONFIG = {
    "minimal_dev": {"accent": "#1e293b", "pad": "30px 34px", "font_sz": "13.5px"},
    "compact_single": {"accent": "#0f766e", "pad": "22px 26px", "font_sz": "12.5px"},
    "dual_column_tech": {"accent": "#1d4ed8", "pad": "30px 34px", "font_sz": "13.5px"},
}


def _render_bullets(bullets) -> str:
    """将要点列表渲染为 `<li>` 序列，过滤纯空白条目。"""
    return "".join(f"<li>{_render_rich_html(b.text)}</li>" for b in bullets if b.text.strip())


def _render_exp_section(title: str, items) -> str:
    """渲染工作/实习经历或项目经历区块 HTML。"""
    if not items:
        return ""
    blocks = []
    for item in items:
        tech = f"<div class='tech'>技术栈：{escape(item.tech_stack)}</div>" if item.tech_stack else ""
        blocks.append(
            f"<div class='exp-item'>"
            f"<div class='exp-head'><strong>{escape(item.organization)}</strong>"
            f"<span class='role'>{escape(item.role)}</span>"
            f"<span class='period'>{escape(item.period)}</span></div>"
            f"{tech}<ul>{_render_bullets(item.bullets)}</ul></div>"
        )
    return f"<section><h2>{escape(title)}</h2>{''.join(blocks)}</section>"


def render_template_html(data: ResumeStructuredData, template_id: str = "minimal_dev") -> str:
    """将结构化简历数据渲染为三套开发者模板之一的完整 A4 HTML 字符串。"""
    p = data.profile
    contact_parts = [x for x in (p.phone, p.email, p.location, p.github) if x]
    contact_html = " · ".join(escape(x) for x in contact_parts)
    summary_html = f"<div class='summary'>{escape(p.summary)}</div>" if p.summary else ""

    edu_html = ""
    if data.education:
        rows = "".join(
            f"<div class='edu-row'><strong>{escape(e.school)}</strong> · {escape(e.major)} ({escape(e.degree)})"
            f"<span class='period'>{escape(e.period)}</span>"
            f"<div class='sub'>{escape(e.highlights)}</div></div>"
            for e in data.education
        )
        edu_html = f"<section><h2>教育背景</h2>{rows}</section>"

    skills_html = ""
    if data.skills:
        skills_html = f"<section><h2>专业技能</h2><ul>{_render_bullets(data.skills)}</ul></section>"

    awards_html = ""
    if data.awards:
        awards_html = f"<section><h2>荣誉奖项</h2><ul>{_render_bullets(data.awards)}</ul></section>"

    exp_html = _render_exp_section("实习 / 工作经历", data.experiences)
    proj_html = _render_exp_section("核心项目经历", data.projects)

    cfg = _TEMPLATE_CONFIG.get(template_id, _TEMPLATE_CONFIG["minimal_dev"])
    accent = cfg["accent"]
    pad = cfg["pad"]
    font_sz = cfg["font_sz"]

    body_layout = (
        f"<div class='dual'><aside>{skills_html}{edu_html}{awards_html}</aside><main>{exp_html}{proj_html}</main></div>"
        if template_id == "dual_column_tech"
        else f"{edu_html}{skills_html}{exp_html}{proj_html}{awards_html}"
    )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<style>
  @page {{ size: A4; margin: 0; }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    width: 794px; min-height: 1123px; background: #fff; color: #0f172a;
    font-family: "Microsoft YaHei", "PingFang SC", -apple-system, sans-serif;
    padding: {pad}; font-size: {font_sz}; line-height: 1.55;
  }}
  header {{ border-bottom: 2px solid {accent}; padding-bottom: 12px; margin-bottom: 14px; }}
  header h1 {{ font-size: 24px; color: #0f172a; }}
  .title {{ font-size: 14px; color: {accent}; font-weight: 700; margin-top: 2px; }}
  .contact {{ font-size: 12px; color: #475569; margin-top: 6px; }}
  .summary {{ font-size: 12.5px; color: #334155; margin-top: 6px; }}
  section {{ margin-bottom: 14px; }}
  h2 {{
    font-size: 14.5px; color: {accent}; border-bottom: 1px solid #cbd5e1;
    padding-bottom: 4px; margin-bottom: 8px;
  }}
  .exp-item {{ margin-bottom: 10px; }}
  .exp-head {{ display: flex; gap: 10px; align-items: baseline; }}
  .role {{ color: #334155; font-weight: 600; }}
  .period {{ margin-left: auto; color: #64748b; font-size: 12px; }}
  .tech {{ font-size: 12px; color: #475569; margin: 2px 0 4px; }}
  ul {{ padding-left: 18px; }}
  li {{ margin-bottom: 4px; }}
  .edu-row {{ margin-bottom: 6px; }}
  .sub {{ font-size: 12px; color: #475569; }}
  .dual {{ display: grid; grid-template-columns: 230px 1fr; gap: 20px; }}
</style>
</head>
<body>
  <header>
    <h1>{escape(p.name or '候选人简历')}</h1>
    <div class="title">{escape(p.title)}</div>
    <div class="contact">{contact_html}</div>
    {summary_html}
  </header>
  {body_layout}
</body>
</html>"""


def _compute_edited_block_width(page, block) -> float:
    """为单行已编辑文本块计算防撞宽度：允许适度向右扩展，同时避免与同行右侧邻块重叠。"""
    if not (block.single_line and "\n" not in block.text):
        return block.width
    nearest_right_x: float | None = None
    b_top, b_bottom = block.y, block.y + block.height
    for other in page.blocks:
        if other.block_id == block.block_id or other.hidden:
            continue
        o_top, o_bottom = other.y, other.y + other.height
        # 仅检测在垂直方向上有实质交集的同行邻块
        if min(b_bottom, o_bottom) <= max(b_top, o_top) + 1.0:
            continue
        if other.x >= block.x + block.width - 2.0:
            if nearest_right_x is None or other.x < nearest_right_x:
                nearest_right_x = other.x
    max_w = (
        nearest_right_x - block.x - 4.0
        if nearest_right_x is not None
        else page.width - block.x - 8.0
    )
    max_w = max(block.width, max_w)
    # 单行微调最多向右预留 1.5 倍字号（至少 16pt）的安全余量
    desired = block.width + max(block.font_size * 1.5, 16.0)
    return round(min(max_w, desired), 2)


def render_original_layout_html(layout: OriginalLayoutDocument, assets_dir: Path | None = None) -> str:
    """将 OriginalLayoutDocument 渲染为独立 HTML（PDF 走底图局部覆盖层，DOCX 走段落流式降级方案）。"""
    if layout.source_type == "pdf":
        page_w = layout.pages[0].width if layout.pages else 595.0
        page_h = layout.pages[0].height if layout.pages else 842.0
        pages_html = []
        for page in layout.pages:
            bg_css = ""
            clean_bg_data_uri = ""
            if assets_dir:
                orig_name = page.original_image or f"orig_page_{page.page_index}.png"
                orig_file = assets_dir / orig_name
                clean_file = assets_dir / page.background_image if page.background_image else None

                # 页面主背景优先贴 100% 未擦除原图，缺失时再回退到擦字底图
                page_bg_file = orig_file if orig_file.exists() else (
                    clean_file if (clean_file is not None and clean_file.exists()) else None
                )
                if page_bg_file is not None:
                    b64 = base64.b64encode(page_bg_file.read_bytes()).decode("ascii")
                    bg_css = f"background-image:url('data:image/png;base64,{b64}');background-size:100% 100%;"

                # 擦字后的干净底图转 Data URI，用于仅局部遮盖被修改或被隐藏的文本块区域
                if clean_file is not None and clean_file.exists():
                    clean_b64 = base64.b64encode(clean_file.read_bytes()).decode("ascii")
                    clean_bg_data_uri = f"data:image/png;base64,{clean_b64}"

            hidden_masks_html: list[str] = []
            edited_blocks_html: list[str] = []
            for b in page.blocks:
                if not b.edited and not b.hidden:
                    # 未改动的块完全不输出 DOM，保证保留 100% 原始 PDF 像素细节
                    continue

                # 通过 negative background-position 精准裁出该块坐标对应的干净背景切片遮盖原字
                patch_css = (
                    f"background-image:url('{clean_bg_data_uri}');"
                    f"background-position:-{b.x}pt -{b.y}pt;"
                    f"background-size:{page.width}pt {page.height}pt;"
                    "background-repeat:no-repeat;"
                    if clean_bg_data_uri
                    else "background-color:#fff;"
                )
                if b.hidden:
                    # 被框选合并吸收的子块：仅用干净背景切片遮盖原字（z-index: 1）
                    hidden_masks_html.append(
                        f"<div style='position:absolute;z-index:1;left:{b.x}pt;top:{b.y}pt;"
                        f"width:{b.width}pt;height:{b.height}pt;{patch_css}'></div>"
                    )
                else:
                    fw = "700" if b.bold else "400"
                    fs = "italic" if b.italic else "normal"
                    ff_css = (
                        f"font-family:{escape(b.font_family, quote=True)};"
                        if b.font_family
                        else ""
                    )
                    lh = b.line_height if b.line_height > 0 else (1.05 if b.single_line else 1.4)
                    indent_css = f"text-indent:{b.text_indent}pt;" if b.text_indent > 0 else ""
                    render_w = _compute_edited_block_width(page, b)
                    # 已修改块置于 z-index: 2，在遮盖原字的同时按原字体/字号/行高/缩进重绘新文本
                    edited_blocks_html.append(
                        f"<div style='position:absolute;z-index:2;left:{b.x}pt;top:{b.y}pt;width:{render_w}pt;"
                        f"min-height:{b.height}pt;font-size:{b.font_size}pt;color:{escape(b.color)};"
                        f"font-weight:{fw};font-style:{fs};{ff_css}{indent_css}line-height:{lh};white-space:pre-wrap;{patch_css}'>{escape(b.text)}</div>"
                    )
            pages_html.append(
                f"<div class='pdf-page' style='position:relative;width:{page.width}pt;height:{page.height}pt;"
                f"overflow:hidden;background-color:#fff;{bg_css}'>"
                f"{''.join(hidden_masks_html)}{''.join(edited_blocks_html)}</div>"
            )
        return (
            "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='UTF-8'>"
            f"<style>@page{{size:{page_w}pt {page_h}pt;margin:0;}}"
            "body{margin:0;padding:0;font-family:'Microsoft YaHei',sans-serif;}"
            ".pdf-page{overflow:hidden;}.pdf-page:not(:last-child){page-break-after:always;}</style>"
            f"</head><body>{''.join(pages_html)}</body></html>"
        )

    # DOCX 保真块流式 HTML 降级输出（当本机无 LibreOffice 或导出 PNG 时使用）
    blocks_html = []
    for p in layout.pages:
        for b in p.blocks:
            if b.hidden:
                continue
            fw = "700" if b.bold else "400"
            fs = "italic" if b.italic else "normal"
            ff_css = (
                f"font-family:{escape(b.font_family, quote=True)};"
                if b.font_family
                else ""
            )
            blocks_html.append(
                f"<p style='font-size:{b.font_size}pt;color:{escape(b.color)};font-weight:{fw};font-style:{fs};{ff_css}margin-bottom:8px;'>"
                f"{escape(b.text)}</p>"
            )
    return (
        "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='UTF-8'>"
        "<style>@page{size:A4;margin:16mm;}body{width:794px;padding:34px;font-family:'Microsoft YaHei',sans-serif;line-height:1.6;}</style>"
        f"</head><body>{''.join(blocks_html)}</body></html>"
    )
