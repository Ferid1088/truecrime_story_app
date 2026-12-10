"""The spoken call-to-action, in the main narrator's voice, made once per language and kept.

The voice, model and style come from the narration's own config (audio.json: the language's voice, `engagement.narrator.voice_style`), the
loudness is the narration's (-16 LUFS, two-pass), so it sits in the film like any other block. The text of a language that is on disk is never paid again:
the take's name carries a hash of the text, the voice, the model, the settings and the seed.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from app.core.ai_config import ai_config
from app.documentary import audio as A
from app.documentary import storage
from app.providers.voice import VoiceProvider, VoiceRequest, get_voice_provider

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class SpokenCta:
    language: str
    text: str
    wav: Path
    mp3: Path
    seconds: float
    characters: int
    paid: bool


class CtaVoice:
    def __init__(self, provider: VoiceProvider | None = None):
        self.provider = provider
        self.cfg = ai_config.engagement_settings()

    def cache_dir(self, language: str) -> Path:
        base = Path(self.cfg.narrator.cache_dir)
        return (base if base.is_absolute() else ROOT / base) / language

    def request(self, language: str, text: str) -> VoiceRequest:
        lang = ai_config.voice.languages[language]
        return VoiceRequest(text=text, voice_id=lang.voice_id, model_id=lang.model_id, settings=dict(ai_config.voice.styles[self.cfg.narrator.voice_style]),
                            seed=self.cfg.narrator.seed, language=language, language_code=lang.language_code)

    def key(self, req: VoiceRequest) -> str:
        n = self.cfg.narrator
        payload = json.dumps({"text": req.text, "voice": req.voice_id, "model": req.model_id, "lang": req.language_code, "settings": req.settings,
                              "seed": req.seed, "lufs": n.target_lufs, "lead": n.lead_silence_s, "tail": n.tail_silence_s}, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    def render(self, language: str, text: str | None = None) -> SpokenCta:
        return asyncio.run(self.render_async(language, text))

    async def render_async(self, language: str, text: str | None = None) -> SpokenCta:
        """The language's call-to-action (`text` only to make another text, as the tests do)."""
        n = self.cfg.narrator
        text = text if text is not None else self.cfg.wording_for(language).text
        req = self.request(language, text)
        stem = f"cta__{self.key(req)}"
        folder = self.cache_dir(language)
        wav, mp3, meta = folder / f"{stem}.wav", folder / f"{stem}.mp3", folder / f"{stem}.json"
        if wav.exists() and mp3.exists() and meta.exists():
            info = json.loads(meta.read_text(encoding="utf-8"))
            return SpokenCta(language, text, wav, mp3, info["seconds"], info["characters"], paid=False)
        provider = self.provider or get_voice_provider()
        res = await provider.synthesize(req)
        raw = folder / f"{stem}.raw.mp3"
        storage.write_atomic(raw, res.audio)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:          # two Shorts of one language ask for the same take at once: each makes its own files and moves them in whole, so nobody reads a half-written one
            padded, made_wav, made_mp3 = Path(tmp) / "padded.wav", Path(tmp) / wav.name, Path(tmp) / mp3.name
            A.to_wav(raw, padded, n.sample_rate, lead_silence=n.lead_silence_s, tail_silence=n.tail_silence_s)
            loudness = A.normalize_loudness(padded, made_wav, n.target_lufs, n.true_peak_db, n.lra, n.sample_rate)
            A.encode_mp3(made_wav, made_mp3)
            seconds = A.probe_duration(made_wav)
            os.replace(made_wav, wav)
            os.replace(made_mp3, mp3)
        storage.write_atomic(meta, json.dumps({"language": language, "text": text, "voice_id": res.voice_id,
                                               "model_id": res.model_id, "settings": req.settings, "seed": req.seed, "request_id": res.request_id,
                                               "characters": res.character_cost or len(text), "seconds": seconds, "loudness_before": loudness},
                                              ensure_ascii=False))
        return SpokenCta(language, text, wav, mp3, seconds, res.character_cost or len(text), paid=True)
