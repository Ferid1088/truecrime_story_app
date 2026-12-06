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


class EndingSettings(BaseModel):
    tail_s: float = Field(ge=0)


class EntrySettings(BaseModel):
    """The first seconds of a scene: a first spot, the background voices at these offsets from the scene start (at most as many lines as the card has), their level in LU under the voice, the later spots at
    these fractions of the scene, the grief underscore under every present scene after the death, and the theme before the first scene."""

    spot_at_s: float = Field(ge=0)
    walla_at_s: list[float]
    walla_lu: float = Field(le=0)
    spot_fractions: list[float]
    grief_motif: str
    past_motif_default: str
    theme_open: str
    theme_close: str
    theme_s: float = Field(gt=0)
    theme_voice_delay_s: float = Field(ge=0)
    theme_duck_db: float = Field(ge=0)
    first_scene_s: float = Field(gt=0)             # the first 15 s of a scene hold its bed, a background line and the spot
