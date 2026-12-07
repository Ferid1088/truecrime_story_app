"""The location library: every place the drama can be in is made audible once (a bed, the spots, a murmur where a crowd belongs) from the config's prompts, kept under a hash of the prompt and shared by
all cases and languages. The Director picks locations and spots by name; nothing is generated per case."""

from __future__ import annotations

from pathlib import Path

from app.audiodrama.listener import VerifiedSounds
from app.audiodrama.models import SoundSpec
from app.audiodrama.settings import AudioDramaConfig
from app.audiodrama.studio import SoundStudio


class LocationLibrary:
    def __init__(self, studio: SoundStudio | VerifiedSounds, cfg: AudioDramaConfig):
        self.studio, self.cfg = studio, cfg

    def bed_spec(self, location: str) -> SoundSpec:
        return SoundSpec(cue_id=f"bed:{location}", prompt=self.cfg.sound.locations[location].bed_prompt, seconds=self.cfg.sound.room_tone_seconds, role="bed", duck_db=self.cfg.sound.duck.db)

    def spot_spec(self, location: str, spot: str) -> SoundSpec:
        return SoundSpec(cue_id=f"spot:{location}:{spot}", prompt=self.cfg.sound.locations[location].spots[spot], seconds=self.cfg.sound.spot_seconds, role="event")

    def murmur_spec(self, location: str) -> SoundSpec | None:
        prompt = self.cfg.sound.locations[location].murmur_prompt
        return SoundSpec(cue_id=f"murmur:{location}", prompt=prompt, seconds=self.cfg.sound.room_tone_seconds, role="bed") if prompt else None

    def specs(self, wanted: dict[str, set[str]], crowds: set[str] = frozenset()) -> dict[str, SoundSpec]:
        """The sounds of the wanted locations (`location -> spot names`): the bed and the spots, and the murmur of the locations in `crowds` (where people are present), keyed by their cue ids."""
        out: dict[str, SoundSpec] = {}
        for location, spots in wanted.items():
            for spec in (self.bed_spec(location), self.murmur_spec(location) if location in crowds else None, *(self.spot_spec(location, s) for s in sorted(spots))):
                if spec is not None:
                    out[spec.cue_id] = spec
        return out

    async def files(self, wanted: dict[str, set[str]], crowds: set[str] = frozenset()) -> dict[str, Path]:
        """The normalised files of the wanted sounds (made at the first use, the same file at every later one). A sound the studio gives back as None (the listener rejected every attempt) is left out."""
        paths = {}
        for cue_id, spec in self.specs(wanted, crowds).items():
            path = await self.studio.sound(spec)
            if path is not None:
                paths[cue_id] = path
        return paths

    def custom_spec(self, name: str, prompt: str) -> SoundSpec:
        """A spot made on demand: the placer's prompt with the config's suffix (no music, no speech), cached by that prompt like every library sound."""
        return SoundSpec(cue_id=f"spot:custom:{name}", prompt=f"{prompt.rstrip('. ')}. {self.cfg.staging.spots.on_demand_suffix}".strip(), seconds=self.cfg.sound.spot_seconds, role="event")

    async def custom_files(self, custom: dict[str, str]) -> dict[str, Path]:
        paths = {}
        for name, prompt in custom.items():
            spec = self.custom_spec(name, prompt)
            path = await self.studio.sound(spec)
            if path is not None:
                paths[spec.cue_id] = path
        return paths
