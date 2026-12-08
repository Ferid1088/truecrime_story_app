"""The settings of the Audience Engagement Engine (config/parameters/engagement.json): the fixed subscribe call-to-action of every film."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

SlotKind = Literal["visual", "spoken", "closing"]


class Narrator(BaseModel):
    voice_style: str
    seed: int
    cache_dir: str
    target_lufs: float
    true_peak_db: float
    lra: float
    sample_rate: int
    lead_silence_s: float = Field(ge=0.0)
    tail_silence_s: float = Field(ge=0.0)


class Wording(BaseModel):
    id: str
    text: str


class VisualWording(BaseModel):
    headline: str
    subline: str
    closing_subline: str


class LanguageWording(BaseModel):
    spoken: list[Wording] = Field(min_length=1)
    closing: list[Wording] = Field(min_length=1)
    visual: VisualWording


class LengthTier(BaseModel):
    min_minutes: float
    max_minutes: float
    slots: list[str]


class Slot(BaseModel):
    kind: SlotKind
    seconds: float = Field(gt=0.0)
    from_fraction: float | None = Field(default=None, ge=0.0, le=1.0)
    to_fraction: float | None = Field(default=None, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _window(self):
        if self.kind != "closing" and (self.from_fraction is None or self.to_fraction is None or self.from_fraction >= self.to_fraction):
            raise ValueError("a visual or spoken slot needs from_fraction < to_fraction")
        return self


class Score(BaseModel):
    natural_purpose: float
    chapter_cue: float
    act_boundary: float
    low_emotion_before: float
    low_mystery_before: float
    medium_emotion_before: float
    medium_mystery_before: float
    answers_a_question_before: float
    short_pause_before: float
    centre_of_window: float


class Rules(BaseModel):
    refuse_before_purposes: list[str]
    refuse_after_purposes: list[str]
    refuse_high_mystery_before_open_loop: bool
    refuse_high_emotion_for_spoken: bool
    refuse_pause_after: list[str]
    visual_refuse_high_emotion_and_high_mystery: bool
    natural_purposes: list[str]
    natural_cue_kinds: list[str]
    score: Score


class Animation(BaseModel):
    fade_in_seconds: float = Field(gt=0.0)
    fade_out_seconds: float = Field(gt=0.0)
    rise_pixels: int = Field(ge=0)
    line_draw_seconds: float = Field(gt=0.0)
    anchor_x_fraction: float
    anchor_y_fraction: float
    logo_height_fraction: float
    headline_height_fraction: float
    subline_height_fraction: float
    scrim_alpha: float = Field(ge=0.0, le=1.0)
    scrim_feather_fraction: float = Field(gt=0.0)
    text_colour: tuple[int, int, int]
    accent_colour: tuple[int, int, int]
    opacity: float = Field(gt=0.0, le=1.0)


class Preview(BaseModel):
    seconds: float
    animation_seconds: float
    fps: int
    width: int
    height: int
    ground_top: tuple[int, int, int]
    ground_bottom: tuple[int, int, int]


class EngagementConfig(BaseModel):
    enabled: bool
    narrator: Narrator
    wording: dict[str, LanguageWording]
    length_tiers: list[LengthTier] = Field(min_length=1)
    slots: dict[str, Slot]
    widen_fraction_step: float = Field(ge=0.0)
    widen_steps: int = Field(ge=0)
    min_gap_seconds: float = Field(ge=0.0)
    min_distance_from_end_seconds: float = Field(ge=0.0)
    rules: Rules
    animation: Animation
    preview: Preview

    @model_validator(mode="after")
    def _tiers_use_known_slots(self):
        for tier in self.length_tiers:
            for name in tier.slots:
                if name not in self.slots:
                    raise ValueError(f"length tier names the unknown slot {name!r}")
        return self

    def tier_for(self, minutes: float) -> LengthTier:
        for tier in self.length_tiers:
            if tier.min_minutes <= minutes < tier.max_minutes:
                return tier
        raise ValueError(f"no length tier covers {minutes} minutes")

    def wording_for(self, language: str) -> LanguageWording:
        if language not in self.wording:
            raise KeyError(f"no CTA wording for language {language!r}: it is derived from the approved English one first")
        return self.wording[language]
