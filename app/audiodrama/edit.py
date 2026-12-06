"""Changing the words of one line of a screenplay text, at the rows where that line stands (a speech may be written over several rows, and the same words may stand in other lines)."""

from __future__ import annotations

from app.audiodrama.models import Script


def replace_line(text: str, script: Script, line_id: str, new: str) -> str:
    """The screenplay text with the words of line `line_id` put in its first row (the indentation stays) and its other rows emptied, so that the rows of the other lines keep their numbers: a
    script parsed before the change can go on being used to change the next line. A later parse of the text reads the same screenplay."""
    line = next(i for i in script.lines() if i.id == line_id)
    if not line.rows:
        raise ValueError(f"line {line_id} was not read from a text: it has no rows")
    rows = text.splitlines()
    first = rows[line.rows[0]]
    rows[line.rows[0]] = first[:len(first) - len(first.lstrip())] + new
    for row in line.rows[1:]:
        rows[row] = ""
    return "\n".join(rows)
