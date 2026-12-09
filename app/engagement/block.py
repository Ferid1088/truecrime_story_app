"""The block that goes into the narration: [page turn] [the spoken call-to-action] [silence] [page turn], one wav per language, kept.

The card is on from the start of the block until the last spoken word and then fades out over the card's fade-out time, into the silence; the silence and the closing
page turn are not shown on the card. The story goes on right after the closing page turn."""

from __future__ import annotations

import hashlib
import json
import tempfile
from dataclasses import dataclass
from pathlib import Path

from app.core.ai_config import ai_config
from app.documentary import audio as A
from app.documentary import storage
from app.engagement.sound import PageTurnMaker
from app.engagement.voice import CtaVoice


@dataclass
class BlockAudio:
    wav: Path
    seconds: float            # the whole block, silence included
    active_seconds: float     # how long the card is on: to the last spoken word plus its fade-out
    speech_start: float       # where the spoken words begin and end inside the block (for the subtitle)
    speech_end: float
    characters_paid: int
    sound_eur_assumed: float


class CtaBlockMaker:
    def __init__(self, voice: CtaVoice | None = None, sounds: PageTurnMaker | None = None):
        self.cfg = ai_config.engagement_settings()
        self.voice, self.sounds = voice or CtaVoice(), sounds or PageTurnMaker()

    async def make(self, language: str) -> BlockAudio:
        n, rate = self.cfg.narrator, self.cfg.narrator.sample_rate
        spoken = await self.voice.render_async(language)
        page = await self.sounds.ensure_async()
        silence = self.cfg.block.silence_after_voice_seconds
        key = hashlib.sha256(json.dumps({"order": "page,voice,silence,page", "cta": spoken.wav.name, "page": page.wav.name, "silence": silence}).encode()).hexdigest()[:16]
        wav, meta = self.voice.cache_dir(language) / f"block__{key}.wav", self.voice.cache_dir(language) / f"block__{key}.json"
        speech_start, speech_end = page.seconds + n.lead_silence_s, page.seconds + spoken.seconds - n.tail_silence_s
        active = speech_end + self.cfg.animation.fade_out_seconds
        if not (wav.exists() and meta.exists()):
            wav.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory() as tmp:
                gap = Path(tmp) / "silence.wav"
                A.silence_wav(gap, silence, rate)
                A.concat_wavs([page.wav, spoken.wav, gap, page.wav], wav)
            storage.write_atomic(meta, json.dumps({"language": language, "seconds": A.probe_duration(wav), "active_seconds": active}))
        seconds = round(A.probe_duration(wav), 3)
        return BlockAudio(wav, seconds, round(active, 3), round(speech_start, 3), round(speech_end, 3), spoken.characters if spoken.paid else 0, page.eur_assumed)
