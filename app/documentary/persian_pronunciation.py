"""Pronunciation rules of Persian text that a voice must read right, applied by code after any writer or editor: the month May is "مِی" (said "mey", with the kasra), while "مه" is fog.
The rule reads the words around the word: a day before it, "ماه" or a word that opens a part of the month, or a year after it make it the month; "در مه" alone stays fog."""

from __future__ import annotations

import re

from app.documentary.spoken_numbers.fa_words import MAY, SPOKEN, Words

_WORD = r"(?<![\w‌])"
_END = r"(?![\w‌])"


def _ordinals() -> list[str]:
    """The days of the month as a narrator says them (the written forms and the spoken ones: بیست و پنجم, پونزدهم, سی‌ام, اول, یکم)."""
    found = {"اول", "یکم"}
    for spoken in (False, True):
        words = Words("نه", spoken, 100)
        for day in range(2, 32):
            found.add(words.ordinal(day)[-1])
    found |= {SPOKEN.get(w, w) for w in found}
    return sorted(found, key=len, reverse=True)


_DAY = r"(?:\d{1,2}|[۰-۹]{1,2}|(?:(?:بیست|سی)‌?و?‌?)?(?:" + "|".join(re.escape(w) for w in _ordinals()) + "))"
_OPENS_PART = r"(?:ماه|اوایل|اواسط|اواخر)"
_YEAR = r"(?:\d{3,4}|[۰-۹]{3,4}|دو\s+هزار|هزار)"
_AFTER_DAY_OR_OPENER = re.compile(rf"{_WORD}({_DAY}|{_OPENS_PART})(\s+)مه{_END}")
_BEFORE_YEAR = re.compile(rf"{_WORD}مه(?=\s+{_YEAR}{_END})")


def fix_may(text: str) -> tuple[str, int]:
    """The text with the month May written «مِی», and how many were changed; fog («مه») in any other place stays."""
    changed = 0

    def after(m: re.Match) -> str:
        nonlocal changed
        changed += 1
        return f"{m[1]}{m[2]}{MAY}"

    def before(_m: re.Match) -> str:
        nonlocal changed
        changed += 1
        return MAY

    text = _AFTER_DAY_OR_OPENER.sub(after, text)
    return _BEFORE_YEAR.sub(before, text), changed
