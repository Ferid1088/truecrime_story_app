"""The settings of the feeling chain and of the written dialogue (config/parameters/audiodrama.json: states, time_layers, fillers_by_class, dialogue)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class CardValue(BaseModel):
    """What a state of a scene card (the ladder's words) means in numbers of the line chain: tears, arousal, valence (grief comes from the person's class)."""

    T: float = Field(ge=0, le=1)
    A: float = Field(ge=0, le=1)
    V: float = Field(ge=-1, le=1)


class Steps(BaseModel):
    """How far one line may move a person's feeling: grief only at a trigger, arousal and valence by at most `dA`/`dV`, tears up by `dT_up` (`dT_up_triggered` where the card names a trigger), down by `dT_down`.
    Crying (`cry_T`) needs `ramp_lines` earlier lines of rising tears (from `ramp_min_T`) unless a trigger stands in the card; after it `residue_lines` lines keep tears of `residue_min_T`. A peak
    (tears `peak_T` or arousal `peak_A`) is at most one per `peak_min_gap_s`; a grief or crying delivery is not followed by a light one within `flip_lines` lines."""

    dG: float = Field(gt=0)
    dA: float = Field(gt=0)
    dV: float = Field(gt=0)
    dT_up: float = Field(gt=0)
    dT_up_triggered: float = Field(gt=0)
    dT_down: float = Field(gt=0)
    ramp_lines: int = Field(ge=0)
    ramp_min_T: float = Field(ge=0)
    cry_T: float = Field(gt=0)
    residue_lines: int = Field(ge=0)
    residue_min_T: float = Field(ge=0)
    peak_T: float = Field(gt=0)
    peak_A: float = Field(gt=0)
    peak_min_gap_s: float = Field(ge=0)
    flip_lines: int = Field(ge=1)


class ForbiddenWhenGrief(BaseModel):
    threshold: float = Field(ge=0, le=1)
    markers: list[str]


class StateClass(BaseModel):
    """The first rule whose `when` holds names the delivery a state is acted with (`T_min`, `G_min`, `A_min`, `V_min` are lower, `G_max` an upper bound): the delivery carries speed, tag, level and gap from the config."""

    name: str
    when: dict[str, float]
    delivery: str


class StateSettings(BaseModel):
    grief_floor: dict[str, float]
    card_values: dict[str, CardValue]
    steps: Steps
    forbidden_when_grief: ForbiddenWhenGrief
    flip_light: list[str]
    tempo_step_warn: float = Field(gt=0)
    tempo_step_fail: float = Field(gt=0)
    tempo_sd_min: float = Field(ge=0)
    grief_share_min: float = Field(gt=0, le=1)
    grief_share_G: float = Field(ge=0, le=1)
    classes: list[StateClass]


class PastLayer(BaseModel):
    """People in the past are more relaxed (nobody has died yet): a little quicker, a little louder, a little lighter."""

    tempo_delta: float
    level_db: float
    valence: float
    arousal: float


class TimeLayers(BaseModel):
    past: PastLayer
    past_tempo_check_min_delta: float = Field(ge=0)


class TitleForm(BaseModel):
    """Forms of address for a function (a judge): the forms that fit a man and those that fit a woman. A form for the other gender in a scene with that role is an error."""

    function: str
    male: list[str]
    female: list[str]


class DialogueSettings(BaseModel):
    max_rounds: int = Field(ge=1)
    min_vocatives_words: int = Field(ge=1)
    min_vocatives: int = Field(ge=0)
    talkative_min_share: float = Field(gt=0, le=1)
    talkative_turn_ratio: float = Field(gt=0)
    talkative_min_cutoffs: int = Field(ge=0)
    fillers_tolerance: float = Field(gt=0)
    max_consecutive_filler_starts: int = Field(ge=1)
    context_lines: int = Field(ge=0)
    anchor_keyword_share: float = Field(gt=0, le=1)
    words_min_share: float = Field(gt=0)
    words_max_share: float = Field(gt=0)
    banned_words: dict[str, list[str]]
    forbidden_procedure: dict[str, list[str]]
    title_forms: dict[str, list[TitleForm]]
    filler_starts: dict[str, list[str]]


class ReportSettings(BaseModel):
    """The ranges the measurement report judges against (LU under the voices; the ducked ranges include the duck of the sound settings)."""

    loudness_tolerance_lu: float = Field(gt=0)
    ambience_ducked_lu: tuple[float, float]
    ambience_unducked_lu: tuple[float, float]
    music_under_speech_max_lu: float = Field(le=0)
    max_spots_per_scene: int = Field(ge=0)
    max_spot_repeats: int = Field(ge=0)
    min_motivated_spot_share: float = Field(ge=0, le=1)
    max_music_share_under_speech: float = Field(ge=0, le=1)
