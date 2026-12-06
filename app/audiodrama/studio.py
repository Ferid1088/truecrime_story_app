"""The voices and sounds of a drama: every line is voiced alone (an independent take with its word times), every sound is made from its prompt.
Both are kept in the work folder under a hash of everything that went into them, so nothing is paid for twice."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from app.audiodrama.alignment import words_from_characters
from app.audiodrama.models import Character, Line, SoundSpec, Take, WordTime
from app.audiodrama.settings import AudioDramaConfig
from app.audiodrama.tags import spoken_text
from app.core.ai_config import ai_config
from app.providers.voice.base import VoiceProvider, VoiceProviderError, VoiceRequest


def _digest(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:20]


class TakeStudio:
    def __init__(self, work: Path, provider: VoiceProvider | None = None, cfg: AudioDramaConfig | None = None):
        self.cfg = cfg or ai_config.audiodrama_settings()
        self.dir = work / "takes"
        self.dir.mkdir(parents=True, exist_ok=True)
        if provider is None:
            from app.providers.voice.elevenlabs import ElevenLabsVoiceProvider
            provider = ElevenLabsVoiceProvider()
        self.provider = provider
        self.paid_characters = 0

    def request(self, character: Character, line: Line, attempt: int, language: str) -> VoiceRequest:
        # The words of the line, with its audio tag in front when its tone is acted (drama only; the documentary's narration stays plain text, owner rule of 2026-12-05).
        return VoiceRequest(text=spoken_text(line), voice_id=line.voice_id or character.voice_id, model_id=self.cfg.model_id, settings=dict(self.cfg.voice_settings),
                            seed=self.cfg.seed + attempt, language=language, language_code=language)

    @staticmethod
    def key_of(request: VoiceRequest, language: str) -> str:
        """The name of a take's files: a hash of everything that went into it."""
        return _digest(request.text, request.voice_id, request.model_id, request.settings, request.seed, language)

    def files_of(self, request: VoiceRequest, language: str) -> tuple[Path, Path]:
        key = self.key_of(request, language)
        return self.dir / f"{key}.mp3", self.dir / f"{key}.json"

    async def take(self, character: Character, line: Line, language: str, attempt: int = 0) -> Take:
        request = self.request(character, line, attempt, language)
        audio, meta = self.files_of(request, language)
        if not (audio.exists() and meta.exists()):
            try:
                result = await self.provider.synthesize(request)
            except VoiceProviderError as e:
                raise VoiceProviderError(e.kind, f"{line.id}: {e}") from e
            audio.write_bytes(result.audio)
            words = words_from_characters(result.characters, result.char_starts, result.char_ends)
            if line.tag:
                words = words[next(i for i, w in enumerate(words) if w.text.endswith("]")) + 1:]          # the tag is aligned like a word but is not spoken: it is no word of the line
            if not words:
                raise VoiceProviderError("invalid_output", f"{line.id}: the voice gave no words")
            meta.write_text(json.dumps({"words": [[w.text, w.start, w.end] for w in words], "duration": result.char_ends[-1],
                                        "characters": len(line.text), "cost": result.character_cost}, ensure_ascii=False), encoding="utf-8")
            self.paid_characters += len(request.text)
        data = json.loads(meta.read_text(encoding="utf-8"))
        return Take(line_id=line.id, path=str(audio), words=[WordTime(*w) for w in data["words"]], duration=float(data["duration"]),
                    voice_id=request.voice_id, attempt=attempt)


class SoundStudio:
    def __init__(self, work: Path, provider=None, cfg: AudioDramaConfig | None = None):
        self.cfg = cfg or ai_config.audiodrama_settings()
        self.dir = work / "sounds"
        self.dir.mkdir(parents=True, exist_ok=True)
        if provider is None:
            from app.providers.voice.elevenlabs import ElevenLabsSoundProvider
            provider = ElevenLabsSoundProvider()
        self.provider = provider

    async def sound(self, spec: SoundSpec) -> Path:
        loop = spec.role == "bed"
        path = self.dir / f"{_digest(spec.prompt, round(spec.seconds, 2), loop, self.cfg.prompt_influence)}.mp3"
        if not path.exists():
            audio, _cost = await self.provider.generate(spec.prompt, spec.seconds, loop, self.cfg.prompt_influence)
            path.write_bytes(audio)
        return path
