from pathlib import Path
import re
import docx

_BOLD_TOKEN_RE = re.compile(r"\*\*(.+?)\*\*")


def select_anchor_run_index(paragraph) -> int | None:
    """Return the index of the first run with non-whitespace text, falling back to 0."""
    runs = paragraph.runs
    if not runs:
        return None
    for idx, run in enumerate(runs):
        if run.text.strip():
            return idx
    return 0


def _split_inline_bold(text: str) -> list[tuple[str, bool]]:
    """Split text with **bold** markers into (segment, is_bold) tuples."""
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
    runs = paragraph.runs
    anchor_idx = select_anchor_run_index(paragraph)
    segments = _split_inline_bold(new_text)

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

    if len(segments) == 1 and not segments[0][1]:
        for idx, run in enumerate(runs):
            run.text = new_text if idx == anchor_idx else ""
        return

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
    """Apply text replacements by block_id while preserving run formatting."""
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
