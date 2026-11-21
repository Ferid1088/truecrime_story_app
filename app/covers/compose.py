"""What the covers share: the cover error and the title as a cover shows it (capitals in the Latin scripts, Turkish with its dotted İ). The covers themselves are drawn in code by
covers/triptych.py."""

from __future__ import annotations

from app.core.ai_config import ai_config
from app.thumbnails.compose import RTL

TURKISH_UPPER = str.maketrans({"i": "İ", "ı": "I"})


class CoverError(ValueError):
    pass


def display_title(text: str, language: str) -> str:
    """The title as the cover shows it: capitals in the Latin scripts (Turkish with its dotted İ), as written in Persian and Arabic."""
    if language in RTL:
        return text.strip()
    return text.strip().translate(TURKISH_UPPER).upper() if language == "tr" else text.strip().upper()


def title_issues(text: str) -> list[str]:
    cfg = ai_config.covers_settings().title
    words = len(text.split())
    if words < cfg["min_words"] or words > cfg["max_words"]:
        return [f"the title has {words} words, a cover title has {cfg['min_words']} to {cfg['max_words']}"]
    return []
