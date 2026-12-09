"""The page-turn sound that opens and closes the call-to-action: one soft paper page, made once by the sound generator (the documentary's
ElevenLabs sound provider), cut to its sound with short fades, levelled below the narration and kept for every film and language."""

from __future__ import annotations

import asyncio
import hashlib
import json
import tempfile
from dataclasses import dataclass
from pathlib import Path

from app.core.ai_config import ai_config
from app.documentary import audio as A
from app.documentary import storage

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class PageTurnSound:
    wav: Path
    seconds: float
    paid: bool
    eur_assumed: float


class PageTurnMaker:
    def __init__(self, provider=None):
        self.provider = provider
        self.cfg = ai_config.engagement_settings()

    def folder(self) -> Path:
        base = Path(self.cfg.block.page_turn.cache_dir)
        return base if base.is_absolute() else ROOT / base

    def key(self) -> str:
        p, rate = self.cfg.block.page_turn, self.cfg.narrator.sample_rate
        payload = json.dumps({**p.model_dump(exclude={"cache_dir", "assumed_eur_per_minute"}), "rate": rate}, sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    def ensure(self) -> PageTurnSound:
        return asyncio.run(self.ensure_async())

    async def ensure_async(self) -> PageTurnSound:
        p, rate = self.cfg.block.page_turn, self.cfg.narrator.sample_rate
        stem = f"page_turn__{self.key()}"
        wav, meta = self.folder() / f"{stem}.wav", self.folder() / f"{stem}.json"
        if wav.exists() and meta.exists():
            return PageTurnSound(wav, json.loads(meta.read_text(encoding="utf-8"))["seconds"], False, 0.0)
        if self.provider is None:
            from app.providers.voice.elevenlabs import ElevenLabsSoundProvider

            self.provider = ElevenLabsSoundProvider()
        audio, characters = await self.provider.generate(p.prompt, p.seconds, False, p.prompt_influence)
        raw = self.folder() / f"{stem}.raw.mp3"
        storage.write_atomic(raw, audio)
        with tempfile.TemporaryDirectory() as tmp:
            full = Path(tmp) / "full.wav"
            A.to_wav(raw, full, rate)
            on, off = A.audible_span(full, p.trim_floor_db)
            if off <= on:
                raise RuntimeError("the generated page-turn sound has no audible part")
            start, end = max(0.0, on - p.lead_keep_ms / 1000), off + p.tail_keep_ms / 1000
            cut = Path(tmp) / "cut.wav"
            A.to_wav(full, cut, rate, start=start, end=end, fade_in=p.fade_in_ms / 1000, fade_out=p.fade_out_ms / 1000)
            loudness = A.normalize_loudness(cut, wav, p.target_lufs, p.true_peak_db, p.lra, rate)
        seconds = A.probe_duration(wav)
        eur = seconds / 60 * p.assumed_eur_per_minute
        storage.write_atomic(meta, json.dumps({"prompt": p.prompt, "seconds": seconds, "generated_seconds": p.seconds, "characters": characters, "loudness_before": loudness,
                                               "eur_assumed": eur, "trimmed": {"start": start, "end": end}}, ensure_ascii=False))
        return PageTurnSound(wav, seconds, True, round(p.seconds / 60 * p.assumed_eur_per_minute, 4))
