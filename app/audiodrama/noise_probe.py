"""Where does a hiss come from? The finished timeline is mixed in layers (voices only, with the room tone, with the beds, with the music, everything) and a slice of each is heard by the audio listener model, which says
whether a tape-like hiss is audible and what it hears behind the voice. Measurement and diagnosis only (the QA check on the master is `checks.max_pause_hf_dbfs`); it costs a few listener calls."""

from __future__ import annotations

import base64
import json
import tempfile
from pathlib import Path

import numpy as np

from app.agents.runner import run_agent
from app.audiodrama import media
from app.audiodrama.mixer import Mixer
from app.audiodrama.timeline import Timeline
from app.core.ai_config import ai_config
from app.core.prompts import prompt
from app.providers.generation import get_generation_provider


class _Layered(Mixer):
    """A mixer that leaves out layers: the room tone (`room`) and, through the timeline given to it, beds and music."""

    room = True

    def room_tone(self, size: int) -> np.ndarray:
        return super().room_tone(size) if self.room else np.zeros((size, 2), dtype=np.float32)


async def probe(timeline: Timeline, slices: list[tuple[float, float]], seconds: float = 14.0) -> list[dict]:
    """For each slice start (clock seconds) the four layer mixes and the whole, each with the listener's answer."""
    cfg = ai_config.audiodrama_settings()
    gen = get_generation_provider()
    variants = {
        "voices only": (False, False, False), "voices + room tone": (True, False, False), "voices + beds": (False, True, False), "voices + music": (False, False, True), "everything": (True, True, True)}
    out = []
    for start, _ in slices:
        for name, (room, beds, music) in variants.items():
            layered = Timeline(clips=[c for c in timeline.clips if music or c.kind != "music"], beds=[b for b in timeline.beds if (beds and b.kind != "music") or (music and b.kind == "music")],
                               silences=timeline.silences, events=timeline.events, total=timeline.total)
            mixer = _Layered(cfg.mix, cfg.seed, cfg.loudness)
            mixer.room = room
            master, _report = mixer.render(layered)
            a, b = int(start * mixer.rate), int((start + seconds) * mixer.rate)
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "slice.mp3"
                media.encode_mp3(master[a:b], path, mixer.rate, cfg.mix.mp3_kbps)
                data = "data:audio/mpeg;base64," + base64.b64encode(path.read_bytes()).decode()
            got, _ = await run_agent("audiodrama_noise_listener", gen, json.dumps({"variant": name}), system=prompt("audiodrama/noise_listener"), images=[data])
            out.append({"slice_start_s": start, "variant": name, **(got if isinstance(got, dict) else {})})
    return out
