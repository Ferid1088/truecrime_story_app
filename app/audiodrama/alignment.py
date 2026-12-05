"""From the provider's time of every character to the time of every word."""

from __future__ import annotations

from app.audiodrama.models import WordTime


def words_from_characters(characters: list[str], starts: list[float], ends: list[float]) -> list[WordTime]:
    """Words are what stands between spaces. A mark that has no letter or digit in it (a dash, dots) is no word: it has no time of its own."""
    words: list[WordTime] = []
    text, first, last = "", None, None

    def close():
        nonlocal text, first, last
        if text and any(c.isalnum() for c in text) and first is not None:
            words.append(WordTime(text=text, start=first, end=last))
        text, first, last = "", None, None

    for char, start, end in zip(characters, starts, ends, strict=True):
        if char.isspace():
            close()
            continue
        if first is None:
            first = start
        text += char
        last = end
    close()
    return words
