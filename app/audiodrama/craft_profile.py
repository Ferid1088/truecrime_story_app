"""The craft profile (`config/parameters/craft_profile.json`): measurable patterns of professional audio dramas with the sources they come from and how they were established. It supplies short inspiration
lines to the writer's and the critic's prompts and the ranges the checks are calibrated against. Only patterns and short paraphrased notes are stored."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from app.core.ai_config import CONFIG_DIR

PROFILE_FILE = Path(CONFIG_DIR) / "parameters" / "craft_profile.json"


@lru_cache(maxsize=1)
def profile() -> dict:
    if not PROFILE_FILE.exists():
        return {}
    return json.loads(PROFILE_FILE.read_text(encoding="utf-8")).get("craft_profile", {})


def hints(language: str, topics: tuple[str, ...] = ()) -> str:
    """One line per pattern that applies to the language (and the topics, when given): the writer hint with its range and how well it is established."""
    rows = [p for p in profile().get("patterns", []) if (not topics or p.get("topic") in topics) and ("all" in p.get("languages", ["all"]) or language in p.get("languages", []))]
    rows += [{"writer_hint": note, "confidence": "language note", "range": None} for note in profile().get("language_notes", {}).get(language, []) if isinstance(note, str)]
    if not rows:
        return ""
    lines = []
    for p in rows:
        rng = p.get("range")
        span = f" ({rng.get('min')}..{rng.get('max')} {rng.get('unit')})" if isinstance(rng, dict) and rng.get("min") is not None else ""
        lines.append(f"- {p.get('writer_hint') or p.get('statement')}{span} [{p.get('confidence')}]")
    return "CRAFT PROFILE of professional audio dramas (patterns from research; guides, not quotas)\n" + "\n".join(lines)
