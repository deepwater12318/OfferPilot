from pathlib import Path
import docx


def _replace_paragraph_preserving_style(paragraph, new_text: str) -> None:
    if not paragraph.runs:
        paragraph.text = new_text
        return
    paragraph.runs[0].text = new_text
    for extra_run in paragraph.runs[1:]:
        extra_run.text = ""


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
