"""Sound staging with levels that do not depend on the sound model: every file is brought to its layer's reference loudness before it is staged, the layers sit at fixed distances under the voice,
a bed ducks under speech with an attack and a release, the master is limited against a true-peak ceiling, and the master never holds digital zero (silence is a room)."""

from __future__ import annotations

import asyncio

import numpy as np
import pytest
from audiodrama_support import RATE, tone, wav_bytes

from app.audiodrama import media
from app.audiodrama.mixer import Mixer
from app.audiodrama.models import SoundSpec
from app.audiodrama.qa import QualityChecker
from app.audiodrama.settings import AudioDramaConfig
from app.audiodrama.studio import SoundStudio
from app.audiodrama.timeline import Bed, Clip, Timeline
from app.core.ai_config import ai_config
from app.providers.voice.elevenlabs import ElevenLabsSoundProvider

CFG = ai_config.audiodrama_settings()
SOUND = CFG.sound


class QuietSounds:
    """A sound model that makes a very quiet tone (like the room tones of the first test: -65 LUFS) and records what it was asked."""

    def __init__(self, level: float = 0.001):
        self.level, self.calls = level, []

    async def generate(self, prompt, seconds, loop, influence, model_id=None):
        self.calls.append((prompt, seconds, loop, model_id))
        return wav_bytes(tone(seconds, self.level, 300.0)), None


def lufs_of(path) -> float:
    return media.measure_loudness(path)[0]


def make(tmp_path, spec: SoundSpec, sounds=None) -> tuple:
    sounds = sounds or QuietSounds()
    return asyncio.run(SoundStudio(tmp_path, sounds, CFG).sound(spec)), sounds


@pytest.mark.parametrize(("role", "kind", "layer"), [("bed", "sfx", "bed"), ("event", "sfx", "spot"), ("event", "music", "music"), ("bed", "music", "music")])
def test_a_sound_ends_within_half_an_lu_of_its_layers_reference_whatever_the_model_made(tmp_path, role, kind, layer):
    quiet = SoundSpec("C1", "a room", 4.0, role=role, kind=kind)
    path, _ = make(tmp_path, quiet)
    raw, _normalised = SoundStudio(tmp_path, QuietSounds(), CFG).files_of(quiet)
    assert lufs_of(raw) < -55, "the fixture is as quiet as the first test's beds"
    assert lufs_of(path) == pytest.approx(SOUND.reference_lufs[layer], abs=0.5)
    assert path.name.endswith(f"_{layer}_{SOUND.reference_lufs[layer]:g}.wav")


def test_the_models_own_file_is_kept_beside_the_normalised_one_and_nothing_is_paid_twice(tmp_path):
    spec = SoundSpec("C1", "a room", 3.0, role="bed")
    path, sounds = make(tmp_path, spec)
    raw, normalised = SoundStudio(tmp_path, sounds, CFG).files_of(spec)
    assert raw.exists() and normalised == path and raw != normalised
    asyncio.run(SoundStudio(tmp_path, sounds, CFG).sound(spec))
    assert len(sounds.calls) == 1


def test_the_model_and_the_reference_are_part_of_the_cache_key(tmp_path, monkeypatch):
    spec = SoundSpec("C1", "a room", 3.0, role="bed")
    studio = SoundStudio(tmp_path, QuietSounds(), CFG)
    raw, normalised = studio.files_of(spec)
    monkeypatch.setattr(SOUND, "model", "another_model")
    other_raw, _ = studio.files_of(spec)
    monkeypatch.setitem(SOUND.reference_lufs, "bed", -33.0)
    assert other_raw != raw and studio.files_of(spec)[1] != normalised


def test_the_sound_provider_is_asked_for_the_configured_model(tmp_path):
    path, sounds = make(tmp_path, SoundSpec("C1", "a room", 3.0, role="bed"))
    assert sounds.calls[0][3] == SOUND.model == "eleven_text_to_sound_v3" and sounds.calls[0][2] is True
    _, once = make(tmp_path / "x", SoundSpec("C2", "a knock", 2.0, role="event"))
    assert once.calls[0][3] == SOUND.model and once.calls[0][2] is False


def test_the_provider_sends_the_model_it_is_given_and_a_loop_without_one_uses_the_config(monkeypatch):
    sent = []

    class Probe(ElevenLabsSoundProvider):
        def __init__(self):
            self.cfg, self.api_key = ai_config.voice.elevenlabs, "key"

        async def _post(self, url, body):
            sent.append(body)
            return 200, b"audio", {}

    asyncio.run(Probe().generate("rain", 3.0, True, 0.5, "eleven_text_to_sound_v3"))
    asyncio.run(Probe().generate("rain", 3.0, True, 0.5))
    asyncio.run(Probe().generate("knock", 2.0, False, 0.5))
    assert sent[0]["model_id"] == "eleven_text_to_sound_v3" and sent[0]["loop"] is True
    assert sent[1]["model_id"] == ai_config.voice.elevenlabs.sound_loop_model
    assert "model_id" not in sent[2] and "loop" not in sent[2]


def test_a_silent_sound_is_refused_not_staged(tmp_path):
    spec = SoundSpec("C1", "silence", 3.0, role="bed")
    with pytest.raises(media.MediaError, match="no measurable loudness"):
        asyncio.run(SoundStudio(tmp_path, QuietSounds(level=0.0), CFG).sound(spec))


def test_the_sound_settings_name_every_layer_and_a_layer_may_not_be_missing():
    data = CFG.model_dump(by_alias=True)
    del data["sound"]["levels_lu"]["music"]
    with pytest.raises(ValueError, match="layers"):
        AudioDramaConfig(**data)
    assert SOUND.gain_db("bed", -20.0) == pytest.approx(-20.0 + SOUND.levels_lu["bed"] - SOUND.reference_lufs["bed"])


def scene(tmp_path):
    """One spoken line over a bed that the sound model made at -65 LUFS, as the timeline stages them."""
    bed, _ = make(tmp_path, SoundSpec("room:a", "room", 6.0, role="bed"))
    voice = tmp_path / "v.wav"
    voice.write_bytes(wav_bytes(tone(6.0, 0.1, 440.0)))
    mixer = Mixer(CFG.mix, CFG.seed, CFG.loudness)
    clip = Clip(track="a", kind="voice", ref="L1", path=str(voice), at=0.0, offset=0.0, length=6.0, perspective="narration")
    return mixer, Timeline(clips=[clip], beds=[Bed("room:a", str(bed), 0.0, 6.0, SOUND.gain_db("bed", CFG.loudness.target_lufs), SOUND.duck.db, "room")], total=6.0)


def test_a_beds_layer_alone_sits_in_the_configured_range_under_the_voice_layer_and_ducked_in_the_quiet_range(tmp_path):
    mixer, timeline = scene(tmp_path)
    layers = mixer.layer_levels(timeline)
    assert CFG.report.ambience_unducked_lu[0] <= layers["beds_unducked_lu_under_voices"] <= CFG.report.ambience_unducked_lu[1], layers
    assert layers["beds_lu_under_voices"] < layers["beds_unducked_lu_under_voices"]
    assert CFG.report.ambience_ducked_lu[0] <= SOUND.levels_lu["bed"] - SOUND.duck.db <= CFG.report.ambience_ducked_lu[1]       # the owner's wish: a bed about -26..-24 LU under the voice


def test_the_duck_has_the_configured_depth_attack_and_release():
    mixer = Mixer(CFG.mix, CFG.seed, CFG.loudness)
    envelope = mixer.duck_envelope([(5.0, 8.0)], 0.0, 15 * RATE, SOUND.duck.db)
    at = lambda t: float(envelope[int(t * RATE)])           # noqa: E731
    low = 10 ** (-SOUND.duck.db / 20)
    assert at(2.0) == 1.0 and at(12.0) == 1.0
    assert at(6.5) == pytest.approx(low, abs=1e-3)
    assert at(5.0 - SOUND.duck.attack_s) == pytest.approx(1.0, abs=1e-3)           # the fall starts attack_s before the voice and has ended where it starts
    assert at(5.0) == pytest.approx(low, abs=1e-3)
    assert at(8.0) == pytest.approx(low, abs=1e-3)
    assert at(8.0 + SOUND.duck.release_s) == pytest.approx(1.0, abs=1e-3)
    assert 0.9 * low < at(8.0 + SOUND.duck.release_s / 2) < 1.0 and at(8.0 + SOUND.duck.release_s / 2) > low * 1.05


def test_the_limiter_holds_a_hot_signal_under_the_true_peak_ceiling(tmp_path):
    """The Hamid case: samples that stay under full scale while the signal between them is 2.5 dB over it."""
    n = np.arange(3 * RATE)
    hot = (1.34 * np.sin(2 * np.pi * (RATE / 4) / RATE * n + np.pi / 4)).astype(np.float32)
    assert np.abs(hot).max() < 0.96
    stereo = np.stack([hot, hot], axis=1)
    mixer = Mixer(CFG.mix, CFG.seed, CFG.loudness)
    assert 20 * np.log10(mixer.true_peak(stereo).max()) > 2.0
    limited, report = mixer._limit(stereo)
    assert media.measure_samples(limited, RATE)[1] <= -1.0                     # ffmpeg's meter (it reads this near-Nyquist tone about 0.6 dB high)
    spectrum = np.fft.rfft(limited[:, 0].astype(np.float64))                    # an independent 4x oversampling by the FFT
    over = np.fft.irfft(np.concatenate([spectrum, np.zeros(3 * len(spectrum))]), 4 * len(limited)) * 4
    assert 20 * np.log10(np.abs(over).max()) == pytest.approx(CFG.mix.true_peak_db, abs=0.05) and report.limited_share > 0.9


def test_a_quiet_mix_is_left_alone_by_the_limiter():
    mixer = Mixer(CFG.mix, CFG.seed, CFG.loudness)
    quiet = np.stack([tone(1.0, 0.1)] * 2, axis=1)
    limited, report = mixer._limit(quiet)
    assert report.limited_share == 0.0 and np.array_equal(limited, quiet)


def test_a_stretch_of_digital_zero_is_found_and_the_qa_names_it():
    mixer = Mixer(CFG.mix, CFG.seed, CFG.loudness)
    master = np.stack([tone(3.0, 0.1)] * 2, axis=1)
    master[int(1.0 * RATE):int(1.5 * RATE)] = 0.0
    master[int(2.0 * RATE):int(2.1 * RATE)] = 0.0            # a gap this short is allowed
    _, report = mixer._limit(master)
    assert [(round(a, 2), round(b, 2)) for a, b in report.digital_gaps] == [(1.0, 1.5)]
    found = QualityChecker(mixer, CFG)._digital_silence(report)
    assert [f.kind for f in found] == ["digital_silence"] and "1.00-1.50" in found[0].message


def test_a_rendered_mix_holds_no_digital_zero_even_where_nothing_plays(tmp_path):
    voice = tmp_path / "v.wav"
    voice.write_bytes(wav_bytes(np.concatenate([tone(1.0, 0.1), np.zeros(RATE * 3, dtype=np.float32), tone(1.0, 0.1)])))
    mixer = Mixer(CFG.mix, CFG.seed, CFG.loudness)
    clip = Clip(track="a", kind="voice", ref="L1", path=str(voice), at=0.0, offset=0.0, length=5.0, perspective="narration")
    master, report = mixer.render(Timeline(clips=[clip], total=5.0))
    assert report.digital_gaps == [] and float(np.abs(master[2 * RATE:3 * RATE]).max()) > 1e-4
    rms_db = 20 * np.log10(float(np.sqrt(np.mean(master[2 * RATE:3 * RATE] ** 2))))
    assert rms_db == pytest.approx(CFG.mix.noise_floor_db, abs=1.5)


def test_the_room_tone_is_not_part_of_a_stem(tmp_path):
    voice = tmp_path / "v.wav"
    voice.write_bytes(wav_bytes(tone(1.0, 0.1)))
    mixer = Mixer(CFG.mix, CFG.seed, CFG.loudness)
    clip = Clip(track="a", kind="voice", ref="L1", path=str(voice), at=0.0, offset=0.0, length=1.0, perspective="narration")
    stem, _ = mixer.render(Timeline(clips=[clip], total=3.0), only_track="a")
    assert float(np.abs(stem[2 * RATE:]).max()) == 0.0


def test_the_timeline_stages_a_room_bed_at_the_layers_gain_with_the_configured_duck(tmp_path):
    from audiodrama_support import FakeGen, FakeVoices

    from app.audiodrama.agents import InteractionDirector
    from app.audiodrama.parser import ScriptParser
    from app.audiodrama.production import DramaProduction
    from app.audiodrama.studio import TakeStudio

    bill = CFG.narrator_voice_id
    text = f"x\nCast\nراوی  Bill {bill} narrator\n=====\nScene 1 — a\n=====\n(space: kitchen)\nراوی\n  یک دو.\n"
    script = ScriptParser().parse(text, "fa")
    p = DramaProduction(tmp_path, TakeStudio(tmp_path, FakeVoices()), SoundStudio(tmp_path, QuietSounds(), CFG), InteractionDirector(gen=FakeGen(plan={})))
    asyncio.run(p.prepare(script, tmp_path / "r.review"))
    result = asyncio.run(p.render(script, tmp_path / "r.mp3", tmp_path / "r.review", approved=True))
    [room] = [b for b in result.timeline.beds if b.kind == "room"]
    assert room.gain_db == pytest.approx(SOUND.gain_db("bed", CFG.loudness.target_lufs)) and room.duck_db == SOUND.duck.db
    assert lufs_of(room.path) == pytest.approx(SOUND.reference_lufs["bed"], abs=0.5)
