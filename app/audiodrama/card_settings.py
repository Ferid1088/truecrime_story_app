"""The settings of the plan of an audio drama (config/parameters/audiodrama.json): how long and how fast scenes may be, who may speak, how a person is introduced, how people are cast, what a court may sound like."""

from __future__ import annotations

from pydantic import BaseModel, Field


class DramaLength(BaseModel):
    """`target_minutes` is a SOFT target (owner decision): a drama over or under it only warns. `words_per_second` is the measured speed of the voices, which turns words into seconds."""

    target_minutes: float = Field(gt=0)
    words_per_second: float = Field(gt=0)


class SceneLimits(BaseModel):
    """What a scene may be. Everything but `max_speaking_voices`, `bridge_max_share` and `max_jump_per_s` only warns."""

    min_s: float = Field(gt=0)
    target_s: float = Field(gt=0)
    max_s: float = Field(gt=0)
    min_turns: int = Field(ge=1)
    min_words: int = Field(ge=1)
    max_words_non_court: int = Field(ge=1)
    max_speaking_voices: int = Field(ge=1)
    bridge_max_share: float = Field(gt=0, lt=1)
    bridge_max_s: float = Field(gt=0)
    max_jump_per_s: float = Field(ge=0)
    narrator_line_max_s: float = Field(gt=0)


class NarratorLimits(BaseModel):
    share_max: float = Field(gt=0, lt=1)
    act_share_max: float = Field(gt=0, lt=1)
    sentence_max_words: int = Field(ge=1)
    date_line_max_words: int = Field(ge=1)
    date_line_min_gap_days: int = Field(ge=0)


class Redundancy(BaseModel):
    """No fact is told twice: an anchor is played in one card only (a later mention is a declared callback), and its keywords are not spoken again in a later scene."""

    enabled: bool
    callback_allowed: bool
    min_keywords: int = Field(ge=1)


class Casting(BaseModel):
    """The allocator of voices to roles: a role's age band may differ from the voice's by at most `max_age_distance` bands of `age_bands` (youngest first); every role has its own voice (owner rule)."""

    age_bands: list[str]
    max_age_distance: int = Field(ge=0)


class Court(BaseModel):
    """What a court scene needs. `gavel_allowed` says whether the drama's court scene has a gavel (owner decision: yes; a jurisdiction that has none sets it false and the crowd, usher and hush carry the scene)."""

    gavel_allowed: bool
    movements: int = Field(ge=1)
    max_speaking_voices: int = Field(ge=1)       # a court scene has an usher, a clerk, a judge and both counsel: more voices than other scenes
    required_functions: list[str]
    min_sourced_anchors: int = Field(ge=0)
    gavel_words: list[str]


class CardVocabulary(BaseModel):
    """The words the plan's fields may take. The ladder gives each state its step (two states may share one), `grief_states` are the states a grieving person is in, `past_states` the most a person may feel
    before the death. `phases` and `time_layers` are the plan's two clocks: before or after the death, and the story's present or its past."""

    ladder: dict[str, int]
    grief_states: list[str]
    past_states: list[str]
    max_ladder_step: int = Field(ge=1)
    tiers: list[str]
    functions: list[str]
    kinds: list[str]
    grief_classes: list[str]
    name_statuses: list[str]
    intro_methods: list[str]
    ending_types: list[str]
    transition_types: list[str]
    time_layers: list[str]
    phases: list[str]
    anchor_classes: list[str]
    children: list[str]
    plain_ending: str = "button"          # the ending the program gives a scene whose cliff ending the Director could not place (a cliff belongs to the last scene of an act)
    spots_per_card: int = Field(ge=1)
    walla_lines_min: int = Field(ge=0)
    walla_lines_max: int = Field(ge=0)
    first_turns: int = Field(ge=1)
    hand_off_max_per_act: int = Field(ge=0)
    to_past: str
    to_present: str
    sentence_abbreviations: list[str]
    verify_batch_cards: int = Field(ge=1)
    max_code_merges: int = Field(ge=0)       # how many adjacent cards the program merges itself when the Director did not after the fix rounds
