"""The visual-selection configuration (config/visual_selection.json): every threshold, label and list the module uses."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parents[3] / "config" / "visual_selection.json"
LANGUAGES = ("en", "de", "fa", "ar", "es", "it", "fr", "pt", "tr", "sv")


@lru_cache(maxsize=1)
def settings() -> dict:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))["visual_selection"]


def reload() -> None:
    settings.cache_clear()
