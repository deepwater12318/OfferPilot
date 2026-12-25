"""DOCX 原样式无损回写器。

根据 `block_id` 将用户修改后的文本写回原始 `.docx` 文档的对应段落或表格单元格。
核心策略是保留段落级 XML 属性与“锚点 Run”（首个非空白文本片段）的字体/字号/颜色，
避免直接给 `paragraph.text` 赋值导致整个段落样式丢失；同时支持将 `**加粗**` 标记拆分为加粗 Run。
"""

from pathlib import Path
import re
import docx

# 匹配 Markdown 风格的行内加粗标记 **关键词**
_BOLD_TOKEN_RE = re.compile(r"\*\*(.+?)\*\*")


def select_anchor_run_index(paragraph) -> int | None:
    """选出段落中第一个包含非空白字符的 Run 索引作为样式锚点；若全为空白则回退到第 0 个 Run。"""
    runs = paragraph.runs
    if not runs:
        return None
    for idx, run in enumerate(runs):
        if run.text.strip():
            return idx
    return 0


def _split_inline_bold(text: str) -> list[tuple[str, bool]]:
    """将含 `**加粗**` 标记的文本切分为 `[(片段文本, 是否加粗), ...]` 列表。"""
    if "**" not in text:
        return [(text, False)]
    parts: list[tuple[str, bool]] = []
    last = 0
    for m in _BOLD_TOKEN_RE.finditer(text):
        if m.start() > last:
            parts.append((text[last : m.start()], False))
        parts.append((m.group(1), True))
        last = m.end()
    if last < len(text):
        parts.append((text[last:], False))
    return parts or [(text, False)]


def _copy_run_style(src_run, dst_run, *, force_bold: bool = False) -> None:
    """将源 Run 的字体、字号、颜色及斜体/下划线属性复制到新建 Run。"""
    dst_run.bold = True if force_bold else src_run.bold
    dst_run.italic = src_run.italic
    dst_run.underline = src_run.underline
    if src_run.font.name:
        dst_run.font.name = src_run.font.name
    if src_run.font.size is not None:
        dst_run.font.size = src_run.font.size
    if src_run.font.color and src_run.font.color.rgb:
        dst_run.font.color.rgb = src_run.font.color.rgb


def _replace_paragraph_preserving_style(paragraph, new_text: str) -> None:
    """在保留原有字体样式的前提下替换段落内容，并支持渲染 `**加粗**` 片段。"""
    runs = paragraph.runs
    anchor_idx = select_anchor_run_index(paragraph)
    segments = _split_inline_bold(new_text)

    # 场景 1：原段落没有任何 Run，直接写入文本或新建 Run
    if anchor_idx is None:
        if len(segments) == 1 and not segments[0][1]:
            paragraph.text = new_text
        else:
            paragraph.text = ""
            for seg_text, is_bold in segments:
                run = paragraph.add_run(seg_text)
                if is_bold:
                    run.bold = True
        return

    # 场景 2：无加粗分段时，把新文本写入锚点 Run，其余 Run 置空（不删除 XML 节点以保样式）
    if len(segments) == 1 and not segments[0][1]:
        for idx, run in enumerate(runs):
            run.text = new_text if idx == anchor_idx else ""
        return

    # 场景 3：含加粗分段时，锚点 Run 承接首段，后续分段通过 add_run + _copy_run_style 续写
    anchor_run = runs[anchor_idx]
    for idx, run in enumerate(runs):
        if idx != anchor_idx:
            run.text = ""
    first_text, first_bold = segments[0]
    anchor_run.text = first_text
    if first_bold:
        anchor_run.bold = True
    for seg_text, is_bold in segments[1:]:
        new_run = paragraph.add_run(seg_text)
        _copy_run_style(anchor_run, new_run, force_bold=is_bold)


def write_docx_block_updates(
    source_docx: Path,
    target_docx: Path,
    updates: dict[str, str],
) -> None:
    """按 block_id 将文本更新写入副本 .docx 文件，同时保留原始排版与 Run 级样式。

    block_id 约定（与 extractor.py 提取时一一对应）：
    - 正文段落：`docx_p{段落索引}`
    - 表格单元格段落：`docx_t{表索引}_r{行}_c{列}_p{段落索引}`
    """
    document = docx.Document(source_docx)

    for idx, para in enumerate(document.paragraphs):
        bid = f"docx_p{idx}"
        if bid in updates:
            _replace_paragraph_preserving_style(para, updates[bid])

    for t_idx, table in enumerate(document.tables):
        for r_idx, row in enumerate(table.rows):
            for c_idx, cell in enumerate(row.cells):
                for p_idx, para in enumerate(cell.paragraphs):
                    bid = f"docx_t{t_idx}_r{r_idx}_c{c_idx}_p{p_idx}"
                    if bid in updates:
                        _replace_paragraph_preserving_style(para, updates[bid])

    target_docx.parent.mkdir(parents=True, exist_ok=True)
    document.save(target_docx)
