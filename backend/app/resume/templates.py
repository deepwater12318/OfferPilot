from html import escape
from pathlib import Path
import base64

from app.resume.schemas import OriginalLayoutDocument, ResumeStructuredData

_TEMPLATE_CONFIG = {
    "minimal_dev": {"accent": "#1e293b", "pad": "30px 34px", "font_sz": "13.5px"},
    "compact_single": {"accent": "#0f766e", "pad": "22px 26px", "font_sz": "12.5px"},
    "dual_column_tech": {"accent": "#1d4ed8", "pad": "30px 34px", "font_sz": "13.5px"},
}


def _render_bullets(bullets) -> str:
    return "".join(f"<li>{escape(b.text)}</li>" for b in bullets if b.text.strip())


def _render_exp_section(title: str, items) -> str:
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
    """Render structured resume data into one of the three developer HTML/CSS templates."""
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


def render_original_layout_html(layout: OriginalLayoutDocument, assets_dir: Path | None = None) -> str:
    """Render an OriginalLayoutDocument (PDF canvas overlay or DOCX flow fallback) to standalone HTML."""
    if layout.source_type == "pdf":
        page_w = layout.pages[0].width if layout.pages else 595.0
        page_h = layout.pages[0].height if layout.pages else 842.0
        pages_html = []
        for page in layout.pages:
            bg_css = ""
            if assets_dir and page.background_image:
                bg_file = assets_dir / page.background_image
                if bg_file.exists():
                    b64 = base64.b64encode(bg_file.read_bytes()).decode("ascii")
                    bg_css = f"background-image:url('data:image/png;base64,{b64}');background-size:100% 100%;"
            blocks_html = []
            for b in page.blocks:
                fw = "700" if b.bold else "400"
                blocks_html.append(
                    f"<div style='position:absolute;left:{b.x}pt;top:{b.y}pt;width:{b.width}pt;"
                    f"min-height:{b.height}pt;font-size:{b.font_size}pt;color:{escape(b.color)};"
                    f"font-weight:{fw};line-height:1.25;white-space:pre-wrap;'>{escape(b.text)}</div>"
                )
            pages_html.append(
                f"<div class='pdf-page' style='position:relative;width:{page.width}pt;height:{page.height}pt;"
                f"overflow:hidden;background-color:#fff;{bg_css}'>{''.join(blocks_html)}</div>"
            )
        return (
            "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='UTF-8'>"
            f"<style>@page{{size:{page_w}pt {page_h}pt;margin:0;}}"
            "body{margin:0;padding:0;font-family:'Microsoft YaHei',sans-serif;}"
            ".pdf-page{overflow:hidden;}.pdf-page:not(:last-child){page-break-after:always;}</style>"
            f"</head><body>{''.join(pages_html)}</body></html>"
        )

    # Faithful DOCX block flow fallback HTML
    blocks_html = []
    for p in layout.pages:
        for b in p.blocks:
            fw = "700" if b.bold else "400"
            blocks_html.append(
                f"<p style='font-size:{b.font_size}pt;color:{escape(b.color)};font-weight:{fw};margin-bottom:8px;'>"
                f"{escape(b.text)}</p>"
            )
    return (
        "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='UTF-8'>"
        "<style>@page{size:A4;margin:16mm;}body{width:794px;padding:34px;font-family:'Microsoft YaHei',sans-serif;line-height:1.6;}</style>"
        f"</head><body>{''.join(blocks_html)}</body></html>"
    )
