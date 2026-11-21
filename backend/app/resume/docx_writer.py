from pathlib import Path
import docx


def select_anchor_run_index(paragraph) -> int | None:
    """Return the index of the first run with non-whitespace text, falling back to 0."""
    runs = paragraph.runs
    if not runs:
        return None
    for idx, run in enumerate(runs):
        if run.text.strip():
            return idx
    return 0


def _replace_paragraph_preserving_style(paragraph, new_text: str) -> None:
    runs = paragraph.runs
    anchor_idx = select_anchor_run_index(paragraph)
    if anchor_idx is None:
        paragraph.text = new_text
        return
    for idx, run in enumerate(runs):
        run.text = new_text if idx == anchor_idx else ""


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
