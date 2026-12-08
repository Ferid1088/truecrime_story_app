"""The settings of the character-driven Shorts (config/parameters/character_shorts.json)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field, model_validator

CONFIG = Path(__file__).resolve().parents[3] / "config" / "parameters" / "character_shorts.json"


class Seconds(BaseModel):
    min: float = Field(gt=0)
    max: float = Field(gt=0)
    lead: float = Field(ge=0)
    tail: float = Field(ge=0)
    fade: float = Field(ge=0)
    cta_gap: float = Field(ge=0)


class Score(BaseModel):
    weights: dict[str, float]
    min_total: float
    floors: dict[str, float]
    visual_cap_without_timeline: float
    max_single_turn_share: float
    mechanical_run: int

    @model_validator(mode="after")
    def _weights(self):
        if abs(sum(self.weights.values()) - 1.0) > 1e-6:
            raise ValueError("character_shorts: the criteria weights must add up to 1")
        if set(self.floors) - set(self.weights):
            raise ValueError("character_shorts: a floor names a criterion that has no weight")
        return self


class Differentiation(BaseModel):
    min: float
    same_opening_kind: float
    same_speakers: float
    same_words: float


class Signals(BaseModel):
    generic_openers: list[str]
    first_person: list[str]
    value_words: list[str]
    emotion_words: list[str]
    dependency_phrases: list[str]
    handover_phrases: list[str]
    open_words: list[str]
    resolution_words: list[str]
    visual_words: list[str]
    neutral_tones: list[str]


class SourceType(BaseModel):
    reliability: float
    label: str | None


class Video(BaseModel):
    background: str
    label_center_y: float
    disclosure_seconds: float
    caption_words: int
    label_scale: float


class CharacterShortsConfig(BaseModel):
    count: int = Field(gt=0)
    languages: list[str]
    seconds: Seconds
    min_character_words: int
    score: Score
    differentiation: Differentiation
    signals: Signals
    source_types: dict[str, SourceType]
    labels: dict[str, dict[str, str]]
    cta: dict[str, str]
    video: Video
    narrator_key: str


@lru_cache(maxsize=1)
def settings() -> CharacterShortsConfig:
    return CharacterShortsConfig.model_validate(json.loads(CONFIG.read_text(encoding="utf-8"))["character_shorts"])
