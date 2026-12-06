"""Fakes shared by the audio drama tests: a voice provider that makes a tone as long as the words, a sound provider, and a generation provider."""

import io
import json
import wave
from pathlib import Path

import numpy as np

from app.providers.generation.base import GenerationResult
from app.providers.voice.base import VoiceProvider, VoiceRenderResult

FIXTURE = Path(__file__).parent / "fixtures" / "audiodrama" / "sample.txt"
RATE = 44100


def wav_bytes(samples: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(samples, -1, 1) * 32767).astype(np.int16).tobytes())
    return buffer.getvalue()


def tone(seconds: float, level: float = 0.3, hz: float = 220.0) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    return (level * np.sin(2 * np.pi * hz * t)).astype(np.float32)


class FakeVoices(VoiceProvider):
    """Each word lasts `per_word` seconds after `lead` seconds of silence; a dash or the text's end gets no time of its own."""

    name = "fake"

    def __init__(self, per_word: float = 0.4, lead: float = 0.2, lose_words_for_seed: int | None = None, level: float = 0.3,
                 levels: dict[str, float] | None = None):
        self.per_word, self.lead, self.level, self.lose, self.levels = per_word, lead, level, lose_words_for_seed, levels or {}
        self.requests = []

    def is_configured(self) -> bool:
        return True

    async def synthesize(self, request):
        self.requests.append(request)
        chars, starts, ends, now = [], [], [], self.lead
        for i, word in enumerate(request.text.split()):
            if i:
                chars.append(" "), starts.append(now), ends.append(now)
            for char in word:
                chars.append(char), starts.append(now), ends.append(now + self.per_word / max(1, len(word)))
                now += self.per_word / max(1, len(word))
        if self.lose == request.seed:
            chars, starts, ends = chars[:3], starts[:3], ends[:3]
        audio = wav_bytes(np.concatenate([np.zeros(int(self.lead * RATE), dtype=np.float32), tone(now - self.lead + 0.3, self.levels.get(request.voice_id, self.level))]))
        return VoiceRenderResult(audio=audio, audio_format="wav", characters=chars, char_starts=starts, char_ends=ends, provider="fake",
                                 model_id=request.model_id, voice_id=request.voice_id)


class FakeSounds:
    def __init__(self):
        self.prompts = []

    async def generate(self, prompt, seconds, loop, prompt_influence):
        self.prompts.append((prompt, seconds, loop))
        return wav_bytes(tone(seconds, 0.05, 90.0)), None


class FakeGen:
    """Answers the writer with `screenplay` and the director with `plan`; every call is kept."""

    def __init__(self, screenplay: str = "", plan: dict | list | None = None):
        self.screenplay, self.plans, self.calls = screenplay, (plan if isinstance(plan, list) else [plan or {}]), []

    async def generate_text(self, role, system, user, **extra):
        self.calls.append((role, json.loads(user)))
        text = self.screenplay.pop(0) if isinstance(self.screenplay, list) else self.screenplay
        return GenerationResult(text=text, model="fake", provider="fake")

    async def generate_structured(self, role, system, user, **extra):
        self.calls.append((role, json.loads(user)))
        data = self.plans.pop(0) if len(self.plans) > 1 else self.plans[0]
        return data, GenerationResult(text=json.dumps(data), model="fake", provider="fake")


SAMPLE_PLAN = {
    "profiles": {"اپراتور": {"interruption_tendency": 0.9, "impulsiveness": 0.9}},
    "interactions": [{"line_id": "L004", "type": "hard_interruption", "reason": "the operator cuts in on a frightened caller", "trigger_text": ""}],
    "sounds": [{"cue_id": "C001", "prompt": "a sparse slow piano, cold", "seconds": 10, "role": "bed", "until": "scene_end", "gain_db": -15, "duck_db": 8},
               {"cue_id": "C002", "prompt": "soft wind over grass", "seconds": 5, "role": "event", "gain_db": -9}],
}


TEST_VOICE_IDS = {"George": "JBFqnCBsd6RMkjVDRZzb", "Rachel": "21m00Tcm4TlvDq8ikWAM", "Charlie": "IKne3meq5aSn9XLyUdCD", "Charlotte": "XB0fDUnXU5powFXDhCwa",
                  "Clyde": "2EiwWnXFnvU5JabPnv8n", "Mohsen": "rexsZJO2OhnY5Ihuqj89"}


def install_test_pool(monkeypatch):
    """The fixtures cast voices that are not labelled Persian: for those tests the ranked cast pool is the fixtures' voices and the punctuation rules are out of the way (the cast and
    punctuation tests put the real rules back)."""
    from app.audiodrama.settings import PunctuationRules, RankedVoice
    from app.core.ai_config import ai_config

    cfg = ai_config.audiodrama_settings()
    monkeypatch.setattr(cfg, "voice_ranking", [RankedVoice(rank=n, name=name, id=voice_id, gender="x", age="x", character="test voice", notes="test") for n, (name, voice_id) in enumerate(TEST_VOICE_IDS.items(), 1)])
    monkeypatch.setattr(cfg, "narrator_style", cfg.narrator_style.model_copy(update={"max_formal_ra": 100, "max_markers_per_100_words": 100, "max_average_sentence_words": 1000}))
    monkeypatch.setattr(cfg, "punctuation", PunctuationRules(terminal=cfg.punctuation.terminal, max_words_without_comma=500, max_lines_without_terminal=10**6))
