"""Changing the words of one line of a screenplay text, at the place where that line stands (also when the same words stand in another line)."""

from __future__ import annotations

from app.audiodrama.models import Script


def replace_line(text: str, script: Script, line_id: str, new: str) -> str:
    """The screenplay text with the words of line `line_id` replaced: the occurrence of its words that belongs to that line (counted among the lines that have the same words)."""
    lines = script.lines()
    line = next(i for i in lines if i.id == line_id)
    if line.text == new:
        return text
    before = sum(1 for i in lines[:lines.index(line)] if i.text == line.text)
    start = -1
    for _ in range(before + 1):
        start = text.index(line.text, start + 1)
    return text[:start] + new + text[start + len(line.text):]
