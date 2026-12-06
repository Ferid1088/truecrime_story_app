"""The drama's music: a small library of motifs (a theme, an underscore per time layer and mood, a sting), made once per motif from the config's prompts (identical descriptors, only the instrument differs)
and reused as the same file in every scene, case and language; a motif is never regenerated per case."""

from __future__ import annotations

from pathlib import Path

from app.audiodrama.models import SoundSpec
from app.audiodrama.settings import AudioDramaConfig
from app.audiodrama.studio import SoundStudio


class MotifLibrary:
    def __init__(self, studio: SoundStudio, cfg: AudioDramaConfig):
        self.studio, self.cfg = studio, cfg

    def spec(self, motif: str) -> SoundSpec:
        m = self.cfg.music.motifs[motif]
        return SoundSpec(cue_id=f"motif:{motif}", prompt=m.prompt, seconds=m.seconds, role="bed" if m.loop else "event", kind="music")

    async def files(self, motifs: set[str]) -> dict[str, Path]:
        return {f"motif:{m}": await self.studio.sound(self.spec(m)) for m in sorted(motifs)}
