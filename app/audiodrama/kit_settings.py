"""The settings of how a scene starts, ends and joins the next one (config/parameters/audiodrama.json: transitions, endings, entry)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class TransitionSettings(BaseModel):
    """One way to get from one scene into the next (the recipes of the master design section 11). All seconds.

    `tail_s`: the last scene's sound runs on after its last voice. `fade_s`: its bed (and, where `voice_fade`, its last voice) fades over this long. `silence_s`: the room-tone silence before the next scene.
    `bed_lead_s`: the new bed starts this long before the first voice. `first_level` and `rise_s`: the first line starts at this fraction of its level and rises over `rise_s` (a past scene that
    fades in inside a running conversation). `motif_s` and `motif_fade_in_s`: the scene's motif plays as an underscore this long. `sting`: a sting plays at the scene's start; `first_voice_delay_s` is the pause
    after it before the first voice."""

    tail_s: float = Field(ge=0)
    fade_s: float = Field(ge=0)
    silence_s: float = Field(ge=0)
    bed_lead_s: float = Field(ge=0)
    bed_fade_in_s: float = Field(ge=0)
    first_level: float = Field(gt=0, le=1)
    rise_s: float = Field(ge=0)
    voice_fade: bool = False
    motif_s: float = Field(ge=0)
    motif_fade_in_s: float = Field(ge=0)
    sting: bool = False
    first_voice_delay_s: float = Field(ge=0)
    signature: str = ""            # a motif of `music.motifs` played at the scene's start (the time-jump signature: the same cue at every jump of this kind); the first voice follows after `bed_lead_s`


class EndingSettings(BaseModel):
    tail_s: float = Field(ge=0)


class EntrySettings(BaseModel):
    """The first seconds of a scene: the background voices at these offsets from the scene start (at most as many lines as the card has), their level in LU under the voice, the motif of the emotional
    peak and of an act's closing, and the theme before the first scene."""

    walla_at_s: list[float]
    walla_lu: float = Field(le=0)
    grief_motif: str
    past_motif_default: str
    theme_open: str
    theme_close: str
    theme_s: float = Field(gt=0)
    theme_voice_delay_s: float = Field(ge=0)
    theme_duck_db: float = Field(ge=0)
    first_scene_s: float = Field(gt=0)             # the first 15 s of a scene hold its bed and a background line


class SpotRules(BaseModel):
    """When a spot (a sound heard once) may be in a scene: only where a line or the card gives it a reason, at most `max_per_scene` in a scene, each name at most `max_per_name_per_scene` times, and the same
    name never again in the next scene of the same place unless the card's own movements name it. `before_s`: a spot placed before its line starts this long before the line; `fade_out_s` ends it."""

    max_per_scene: int = Field(ge=0)
    max_per_name_per_scene: int = Field(ge=1)
    repeat_in_next_scene_of_place: bool
    before_s: float = Field(ge=0)
    fade_out_s: float = Field(ge=0)
    whens: list[str]
    min_quote_chars: int = Field(ge=1)
    on_demand: bool = False                         # the spot placer may ask the sound tool for a sound the library does not hold (an animal, a leash, an object), made once per prompt, checked by the listener
    on_demand_name_pattern: str = "^[a-z][a-z_]{2,30}$"
    on_demand_suffix: str = ""                      # added to every on-demand prompt (no music, no speech)
    on_demand_max_prompt_chars: int = Field(default=200, ge=20)


class MusicStaging(BaseModel):
    """Where music is allowed: the theme before the first scene and after the last (the entry settings), the motif at a time jump, a short swell in the gap after an act's last scene (`closing_s`), and one
    emotional peak per drama: the line with the highest tears-plus-grief of the state chain (tears plus grief, 0..2, at least `peak_min`), the motif coming in `peak_lead_s` before it and going `peak_tail_s` after it.
    `cue_lu` is the level of a cue in a silence, `under_speech_lu` of the music under speech (both LU under the voice)."""

    cue_lu: float = Field(le=0)
    under_speech_lu: float = Field(le=0)
    closing_s: float = Field(ge=0)
    closing_fade_in_s: float = Field(ge=0)
    peaks: int = Field(ge=0)
    peak_min: float = Field(ge=0)
    peak_lead_s: float = Field(ge=0)
    peak_tail_s: float = Field(ge=0)
    peak_max_s: float = Field(gt=0)
    peak_fade_s: float = Field(gt=0)
    # The story's music (owner, 2026-12-08: use more music): an underscore of the scene's motif under every scene, narrator-only stretches included, at `underscore_lu` (LU under the voice, ducked under speech),
    # faded in and out over `underscore_fade_s`; the motif is the card's when it is an underscore, else `underscore_default` (`underscore_past_default` in a scene of the past); a stinger (`sting_motif`) at the
    # start of a scene whose card function is one of `sting_functions` (a reveal). 0 / empty = off.
    underscore: bool = False
    underscore_lu: float = Field(default=-24.0, le=0)
    underscore_fade_s: float = Field(default=2.0, ge=0)
    underscore_max_s: float = Field(default=45.0, gt=0)            # the underscore plays at most this long from the start of a scene (music comes in with the scene and gives way to the voices), so music is not one carpet under everything
    underscore_default: str = "present"
    underscore_past_default: str = "past"
    sting_motif: str = "sting"
    sting_functions: list[str] = []


class StagingSettings(BaseModel):
    spots: SpotRules
    music: MusicStaging
    murmur_offset_db: float = Field(le=0)           # a murmur under a scene with people in it lies this far under the scene's bed
