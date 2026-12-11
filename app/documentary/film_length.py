"""The estimated length of a film from its spoken text: speech at the measured narration speed of the language plus the planned breaths and music moments. One place for the film-length gate of a job, the
adaptation's word budget and the condense tool (`app/audiodrama/length_fit.py`), so that they all measure the same way."""

from __future__ import annotations

import math

from app.agents.story import stored_sections
from app.core.ai_config import ai_config
from app.db.models import Case, StoryVersion


def max_minutes(case: Case) -> float:
    """The film-length ceiling of a case: its own (`Case.film_max_minutes`, the owner's order) or the configured limit."""
    return float(case.film_max_minutes or ai_config.documentary.max_film_minutes)


def target_minutes(case: Case) -> float:
    """The estimate a text is brought to: the case's ceiling less the margin the configuration keeps below the limit (`length_fit.target_minutes` against `documentary.max_film_minutes`)."""
    margin = ai_config.documentary.max_film_minutes - ai_config.audiodrama_settings().length_fit.target_minutes
    return max_minutes(case) - margin


def paragraph_count(version: StoryVersion) -> int:
    return sum(len([p for p in s["text"].split("\n\n") if p.strip()]) for s in stored_sections(version))


def breath_minutes(paragraphs: int) -> float:
    return paragraphs * ai_config.audio_direction.paragraph_breath_ms["normal"] / 60000


def pause_minutes(version: StoryVersion, audio_plan: dict | None = None) -> float:
    """The planned breaths and music moments; without an audio plan the film has none counted."""
    if not audio_plan:
        return 0.0
    planned = sum(float((pb.get("after") or {}).get("seconds") or 0) for pb in audio_plan.get("beats") or []) / 60
    return planned + breath_minutes(paragraph_count(version))


def estimate_film_minutes(version: StoryVersion, audio_plan: dict | None = None) -> float:
    words = len((version.story_text or "").split())
    return round(words / ai_config.documentary.wpm(version.language or "en") + pause_minutes(version, audio_plan), 1)


def word_budget(language: str, paragraphs: int, target_minutes: float, plan_pause_minutes: float) -> int:
    """The most words a spoken text of `paragraphs` paragraphs may have so that its estimate stays at `target_minutes` (breaths of the paragraphs and the audio plan's pauses taken off first)."""
    speech = target_minutes - plan_pause_minutes - breath_minutes(paragraphs)
    return max(0, math.floor(speech * ai_config.documentary.wpm(language)))
