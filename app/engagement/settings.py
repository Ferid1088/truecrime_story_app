"""The settings of the Audience Engagement Engine (config/parameters/engagement.json): the fixed subscribe call-to-action of every film."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator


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


class LanguageWording(BaseModel):
    """The call-to-action of a language: the spoken text and the two lines of the card. English is approved by the owner; the other languages are derived
    from it by the native writer and wait for the owner's check."""
    status: Literal["approved", "derived_pending_owner_check"]
    text: str
    headline: str
    subline: str
    back_translation: str | None = None          # of a derived text, made without seeing the English: what the owner checks it against


class Window(BaseModel):
    """The one call-to-action of a film: the whole block (sound, voice, sound, silence) lies between `from_minutes` and `to_minutes` of the film. If no
    line there is allowed the window widens a minute at a time, never beyond `widen_limits_minutes`. A film shorter than `min_film_minutes` gets none."""
    from_minutes: float = Field(gt=0.0)
    to_minutes: float = Field(gt=0.0)
    widen_limits_minutes: tuple[float, float]
    widen_step_minutes: float = Field(ge=0.0)
    min_film_minutes: float = Field(ge=0.0)

    @model_validator(mode="after")
    def _ordered(self):
        lo, hi = self.widen_limits_minutes
        if not lo <= self.from_minutes < self.to_minutes <= hi:
            raise ValueError("the window must lie inside widen_limits_minutes")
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
    refuse_high_emotion: bool
    refuse_pause_after: list[str]
    refuse_tension_peak: bool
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


class PageTurn(BaseModel):
    """The page-turn sound at the start and the end of the call-to-action: made once from this prompt by the sound generator, cut, levelled and kept for all films and languages."""
    prompt: str
    seconds: float = Field(gt=0.0)
    prompt_influence: float = Field(ge=0.0, le=1.0)
    trim_floor_db: float
    lead_keep_ms: int = Field(ge=0)
    tail_keep_ms: int = Field(ge=0)
    fade_in_ms: int = Field(ge=0)
    fade_out_ms: int = Field(ge=0)
    target_lufs: float
    true_peak_db: float
    lra: float
    assumed_eur_per_minute: float = Field(ge=0.0)
    cache_dir: str


class Block(BaseModel):
    """The block put into the narration: page turn, the spoken call-to-action, page turn, then this much silence before the story goes on."""
    silence_after_voice_seconds: float = Field(ge=0.0)
    page_turn: PageTurn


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
    allow_unapproved_wording: bool
    narrator: Narrator
    wording: dict[str, LanguageWording]
    window: Window
    block: Block
    min_distance_from_end_seconds: float = Field(ge=0.0)
    rules: Rules
    animation: Animation
    preview: Preview

    def usable_wording(self, language: str) -> LanguageWording | None:
        """The wording a film of this language may use: an approved one, or a derived one only while the config allows it (None: the film gets no call-to-action)."""
        w = self.wording.get(language)
        return w if w is not None and (w.status == "approved" or self.allow_unapproved_wording) else None

    def wording_for(self, language: str) -> LanguageWording:
        if language not in self.wording:
            raise KeyError(f"no CTA wording for language {language!r}: it is derived from the approved English one first")
        return self.wording[language]
