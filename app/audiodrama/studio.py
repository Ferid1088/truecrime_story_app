"""The voices and sounds of a drama: every line is voiced alone (an independent take with its word times), every sound is made from its prompt.
Both are kept in the work folder under a hash of everything that went into them, so nothing is paid for twice."""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from app.audiodrama import media
from app.audiodrama.alignment import words_from_characters
from app.audiodrama.models import Character, Line, SoundSpec, Take, WordTime
from app.audiodrama.performance import Resolved, config_fingerprint, resolve
from app.audiodrama.settings import AudioDramaConfig
from app.audiodrama.tags import spoken_text
from app.core.ai_config import ai_config
from app.providers.voice.base import VoiceProvider, VoiceProviderError, VoiceRequest


def _digest(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:20]


@dataclass
class Piece:
    """One voiced segment as the voice made it: the file, its words and its length."""

    path: Path
    words: list[WordTime]
    duration: float
    credits: int = 0                  # what the provider charged for the call that made it (0 when it was found by its content)
    unpriced: bool = False            # the call was paid but the provider did not say what it charged


class TakeStudio:
    def __init__(self, work: Path, provider: VoiceProvider | None = None, cfg: AudioDramaConfig | None = None, sounds: NonverbalLibrary | None = None):
        self.cfg = cfg or ai_config.audiodrama_settings()
        self.dir = work / "takes"
        self.dir.mkdir(parents=True, exist_ok=True)
        if provider is None:
            from app.providers.voice.elevenlabs import ElevenLabsVoiceProvider
            provider = ElevenLabsVoiceProvider()
        self.provider = provider
        self.work = work
        self._library = sounds
        self.paid_characters = 0

    def request(self, character: Character, line: Line, attempt: int, language: str) -> VoiceRequest:
        """What the review and the take's name are made from. A plain line: the words (with the audio tag in front when its tone is acted; drama only, owner rule of 2026-12-05) are sent as they are.
        A line with performance markers is sent as several segments (see `_performed`): this request then holds its words with the markers and the config's fingerprint, and is never sent as it is."""
        voice = line.voice_id or character.voice_id
        if line.marked:
            settings = {**self.cfg.voice_settings, "performance": config_fingerprint(self.cfg), "gender": character.gender}
            return VoiceRequest(text=f"{line.tag} {line.marked}" if line.tag else line.marked, voice_id=voice, model_id=self.cfg.model_id, settings=settings, seed=self.cfg.seed + attempt,
                                language=language, language_code=language)
        return VoiceRequest(text=spoken_text(line), voice_id=voice, model_id=self.cfg.model_id, settings=dict(self.cfg.voice_settings),
                            seed=self.cfg.seed + attempt, language=language, language_code=language)

    @staticmethod
    def key_of(request: VoiceRequest, language: str) -> str:
        """The name of a take's files: a hash of everything that went into it."""
        return _digest(request.text, request.voice_id, request.model_id, request.settings, request.seed, language)

    def files_of(self, request: VoiceRequest, language: str) -> tuple[Path, Path]:
        key = self.key_of(request, language)
        return self.dir / f"{key}.mp3", self.dir / f"{key}.json"

    async def _piece(self, request: VoiceRequest, label: str, tagged: bool, files: tuple[Path, Path] | None = None) -> Piece:
        """One voice call, kept under a hash of the whole request or in `files` (the words of a tag are aligned like a word but are not spoken: they are no word of the piece)."""
        key = _digest(request.text, request.voice_id, request.model_id, request.settings, request.seed, request.language, request.previous_text, request.next_text)
        audio, meta = files or (self.dir / f"{key}.mp3", self.dir / f"{key}.json")
        credits, unpriced = 0, False
        if not (audio.exists() and meta.exists()):
            try:
                result = await self.provider.synthesize(request)
            except VoiceProviderError as e:
                raise VoiceProviderError(e.kind, f"{label}: {e}") from e
            audio.write_bytes(result.audio)
            words = words_from_characters(result.characters, result.char_starts, result.char_ends)
            if tagged:
                words = words[next(i for i, w in enumerate(words) if w.text.endswith("]")) + 1:]
            if not words:
                raise VoiceProviderError("invalid_output", f"{label}: the voice gave no words")
            meta.write_text(json.dumps({"words": [[w.text, w.start, w.end] for w in words], "duration": result.char_ends[-1], "characters": len(request.text), "cost": result.character_cost},
                                       ensure_ascii=False), encoding="utf-8")
            self.paid_characters += len(request.text)
            credits, unpriced = int(result.character_cost or 0), result.character_cost is None
        data = json.loads(meta.read_text(encoding="utf-8"))
        return Piece(audio, [WordTime(*w) for w in data["words"]], float(data["duration"]), credits, unpriced)

    async def take(self, character: Character, line: Line, language: str, attempt: int = 0) -> Take:
        request = self.request(character, line, attempt, language)
        if line.marked:
            return await self._performed(character, line, request, language, attempt)
        audio, meta = self.files_of(request, language)
        piece = await self._piece(request, line.id, bool(line.tag), (audio, meta))
        data = json.loads(meta.read_text(encoding="utf-8"))
        return self._tempo(Take(line_id=line.id, path=str(audio), words=[WordTime(*w) for w in data["words"]], duration=float(data["duration"]), voice_id=request.voice_id, attempt=attempt,
                                credits=piece.credits, unpriced=piece.unpriced, voiced_end=media.voiced_end(audio, self.cfg.mix.voiced_end_floor_db)), language)

    # -- a line with performance markers: segments voiced alone, stretched to their speed, joined ----------------------
    async def _performed(self, character: Character, line: Line, request: VoiceRequest, language: str, attempt: int) -> Take:
        audio, meta = self.files_of(request, language)
        credits, unpriced = 0, False
        if not (audio.exists() and meta.exists()):
            parts = resolve(line, self.cfg, line.tag)
            speech = [p for p in parts if p.kind == "speech"]
            requests = []
            for index, part in enumerate(speech):
                before, after = (speech[index - 1].text if index else ""), (speech[index + 1].text if index + 1 < len(speech) else "")
                requests.append(VoiceRequest(text=f"{part.tag} {part.text}" if part.tag else part.text, voice_id=request.voice_id, model_id=request.model_id,
                                             settings={**self.cfg.voice_settings, "stability": part.stability, "style": part.style}, previous_text=before, next_text=after,
                                             seed=request.seed, language=language, language_code=language))
            pieces = await asyncio.gather(*[self._piece(r, f"{line.id}/{i + 1}", bool(p.tag)) for i, (r, p) in enumerate(zip(requests, speech, strict=True))])
            credits, unpriced = sum(p.credits for p in pieces), any(p.unpriced for p in pieces)
            sounds = {p.name: await self._library_of().sound(p.name, character.gender) for p in parts if p.kind == "sound"}
            composed, words, timing = self._compose(parts, iter(pieces), sounds, language)
            media.encode_mp3(np.stack([composed, composed], axis=1), audio, self.cfg.mix.sample_rate, self.cfg.mix.mp3_kbps)
            meta.write_text(json.dumps({"words": [[w.text, w.start, w.end] for w in words], "duration": len(composed) / self.cfg.mix.sample_rate, "characters": len(request.text),
                                        "segments": timing}, ensure_ascii=False), encoding="utf-8")
        data = json.loads(meta.read_text(encoding="utf-8"))
        return Take(line_id=line.id, path=str(audio), words=[WordTime(*w) for w in data["words"]], duration=float(data["duration"]), voice_id=request.voice_id, attempt=attempt,
                    credits=credits, unpriced=unpriced, voiced_end=media.voiced_end(audio, self.cfg.mix.voiced_end_floor_db))

    def _library_of(self) -> NonverbalLibrary:
        if self._library is None:
            self._library = NonverbalLibrary(self.work, cfg=self.cfg)
        return self._library

    def _speed(self, speed: float, language: str) -> float:
        """The pace a segment is played at: its delivery's speed but never slower than the floor (a slow-down is not wanted), times the language's tempo, never faster than the cap."""
        perf = self.cfg.performance
        return min(perf.speed_cap, max(perf.speed_floor, speed) * perf.language_tempo.get(language, 1.0))

    def _tempo(self, take: Take, language: str) -> Take:
        """A plain take (no performance markers) played at the language's tempo: the audio stretched once (pitch kept), the word times and the length divided by the factor; the stretched file is kept beside the take."""
        factor = self._speed(1.0, language)
        if abs(factor - 1.0) < 1e-3:
            return take
        path = Path(take.path)
        stretched = path.with_name(f"{path.stem}_x{factor:.2f}.mp3")
        if not stretched.exists():
            rate = self.cfg.mix.sample_rate
            data = media.time_stretch(media.decode(path, rate), rate, factor)
            media.encode_mp3(np.stack([data, data], axis=1), stretched, rate, self.cfg.mix.mp3_kbps)
        words = [WordTime(w.text, w.start / factor, w.end / factor) for w in take.words]
        return Take(line_id=take.line_id, path=str(stretched), words=words, duration=take.duration / factor, voice_id=take.voice_id, attempt=take.attempt, credits=take.credits, unpriced=take.unpriced,
                    voiced_end=media.voiced_end(stretched, self.cfg.mix.voiced_end_floor_db))

    def _compose(self, parts: list[Resolved], pieces, sounds: dict[str, np.ndarray], language: str) -> tuple[np.ndarray, list[WordTime], list[dict]]:
        """The segments one after the other: each speech piece cut at its first and last word (with a small pad), stretched to its speed, turned by its level, the next one after the silence its delivery
        asks for (a short crossfade where they meet); a sound runs into the speech that follows it by its overlap. The word times are the pieces' words moved to their place and divided by the speed."""
        perf, rate = self.cfg.performance, self.cfg.mix.sample_rate
        cross = int(perf.segment_crossfade_s * rate)
        buffer = np.zeros(0, dtype=np.float32)
        cursor = 0                       # sample where the next thing starts
        words: list[WordTime] = []
        timing: list[dict] = []
        overlap = 0
        for part in parts:
            if part.kind == "sound":
                spec = perf.nonverbal[part.name]
                clip = sounds[part.name][:int(spec.trim_s * rate)] * 10 ** (spec.gain_db / 20)
                buffer, start = self._place(buffer, clip, cursor, 0)
                timing.append({"kind": "sound", "name": part.name, "start": start / rate, "end": (start + len(clip)) / rate})
                overlap = int(spec.overlap_s * rate)
                cursor = max(cursor, start + len(clip) - overlap)
                continue
            piece = next(pieces)
            data = media.decode(piece.path, rate)
            first, last = piece.words[0].start, piece.words[-1].end
            a, b = max(0, int((first - perf.segment_lead_pad_s) * rate)), min(len(data), int((last + perf.segment_tail_pad_s) * rate))
            speed = self._speed(part.speed, language)
            clip = media.time_stretch(data[a:b].copy(), rate, speed) * 10 ** (part.level_db / 20)
            gap = int(part.gap_before_s * rate) if len(buffer) and not overlap else 0
            start_at = max(0, cursor + gap - cross)
            buffer, start = self._place(buffer, clip, start_at, cross)
            offset = start / rate - a / rate / speed
            for w in piece.words:
                words.append(WordTime(w.text, offset + w.start / speed, offset + w.end / speed))
            timing.append({"kind": "speech", "delivery": part.name, "speed": speed, "stability": part.stability, "style": part.style, "start": start / rate,
                           "end": (start + len(clip)) / rate, "gap_before_s": gap / rate, "words": len(piece.words)})
            cursor, overlap = start + len(clip), 0
        return buffer, words, timing

    @staticmethod
    def _place(buffer: np.ndarray, clip: np.ndarray, at: int, cross: int) -> tuple[np.ndarray, int]:
        """The clip put into the buffer from sample `at` (the buffer grows), faded in over `cross` samples when it lands on sound that is already there."""
        end = at + len(clip)
        if end > len(buffer):
            buffer = np.concatenate([buffer, np.zeros(end - len(buffer), dtype=np.float32)])
        piece = clip.copy()
        fade = min(cross, len(piece))
        if fade and at < len(buffer) and np.abs(buffer[at:at + fade]).max(initial=0.0) > 0:
            piece[:fade] *= np.linspace(0.0, 1.0, fade, dtype=np.float32)
        buffer[at:end] += piece
        return buffer, at


class NonverbalLibrary:
    """The sounds that are no word, made once per sound and gender from the config's prompt by the sound model and kept (every language uses the same files)."""

    def __init__(self, work: Path, provider=None, cfg: AudioDramaConfig | None = None):
        self.cfg = cfg or ai_config.audiodrama_settings()
        self.dir = work / "nonverbal"
        self.dir.mkdir(parents=True, exist_ok=True)
        if provider is None:
            from app.providers.voice.elevenlabs import ElevenLabsSoundProvider
            provider = ElevenLabsSoundProvider()
        self.provider = provider
        self.paid_sounds = 0

    async def sound(self, name: str, gender: str) -> np.ndarray:
        spec = self.cfg.performance.nonverbal[name]
        prompt = spec.prompt[gender]
        path = self.dir / f"{name}_{gender}_{_digest(prompt, spec.seconds, self.cfg.prompt_influence, self.cfg.sound.model)[:10]}.mp3"
        if not path.exists():
            audio, _cost = await self.provider.generate(prompt, spec.seconds, False, self.cfg.prompt_influence, self.cfg.sound.model)
            path.write_bytes(audio)
            self.paid_sounds += 1
        return media.decode(path, self.cfg.mix.sample_rate)


class SoundStudio:
    """Beds, spots and music of the drama. The sound model's file is kept as it came (`<hash>.mp3`, the hash of the prompt, length, loop, influence and model) and, beside it, the file brought to the
    reference loudness of its layer (`<hash>_<layer>_<reference>.wav`); only that one is staged."""

    def __init__(self, work: Path, provider=None, cfg: AudioDramaConfig | None = None):
        self.cfg = cfg or ai_config.audiodrama_settings()
        self.dir = work / "sounds"
        self.dir.mkdir(parents=True, exist_ok=True)
        if provider is None:
            from app.providers.voice.elevenlabs import ElevenLabsSoundProvider
            provider = ElevenLabsSoundProvider()
        self.provider = provider

    def files_of(self, spec: SoundSpec) -> tuple[Path, Path]:
        """(the model's own file, the normalised file) of a sound."""
        sound = self.cfg.sound
        parts = (spec.prompt, round(spec.seconds, 2), spec.role == "bed", self.cfg.prompt_influence, sound.model)
        key = _digest(*parts, spec.variant) if spec.variant else _digest(*parts)
        return self.dir / f"{key}.mp3", self.dir / f"{key}_{spec.layer}_{sound.reference_lufs[spec.layer]:g}.wav"

    async def sound(self, spec: SoundSpec) -> Path:
        raw, normalised = self.files_of(spec)
        if not raw.exists():
            audio, _cost = await self.provider.generate(spec.prompt, spec.seconds, spec.role == "bed", self.cfg.prompt_influence, self.cfg.sound.model)
            raw.write_bytes(audio)
        if not normalised.exists():
            sound = self.cfg.sound
            media.normalise(raw, normalised, sound.reference_lufs[spec.layer], sound.peak_ceiling_db, self.cfg.mix.sample_rate)
        return normalised
