"""Every voice sits at one perceived level: the mix gives each take the gain that brings its loudness (LUFS) to the target, under the true-peak ceiling, with a role trim and a small offset per
audio tag after it; the QA reports takes that were off before the gain and takes the ceiling kept off after it. Synthetic tones of different levels; the stored takes are never changed."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from audiodrama_support import tone, wav_bytes

from app.audiodrama import media
from app.audiodrama.mixer import Mixer
from app.audiodrama.qa import QualityChecker
from app.audiodrama.timeline import Clip, Timeline
from app.core.ai_config import ai_config

CFG = ai_config.audiodrama_settings()
LOUD = CFG.loudness


def wav(tmp_path, name, level, seconds=3.0):
    path = tmp_path / name
    path.write_bytes(wav_bytes(tone(seconds, level)))
    return str(path)


def voice(path, **kw):
    return Clip(**{**dict(track="a", kind="voice", ref="L1", path=path, at=0.0, offset=0.0, length=3.0), **kw})


def lufs_of(mixer, clip, tmp_path):
    out = tmp_path / f"{clip.ref}_mixed.wav"
    out.write_bytes(wav_bytes(mixer.signal(clip)))
    return media.measure_loudness(out)[0]


def test_the_loudness_of_a_take_is_measured_in_lufs_and_true_peak(tmp_path):
    quiet, loud = media.measure_loudness(wav(tmp_path, "q.wav", 0.05)), media.measure_loudness(wav(tmp_path, "l.wav", 0.2))
    assert quiet[0] == pytest.approx(-29.9, abs=0.3) and loud[0] - quiet[0] == pytest.approx(12.0, abs=0.3) and loud[1] > quiet[1]


def test_takes_of_different_levels_come_out_at_the_target_within_the_allowed_deviation(tmp_path):
    mixer = Mixer(CFG.mix, CFG.seed, LOUD)
    results = []
    for level in (0.03, 0.06, 0.1):          # about 1 to 2 LU apart would be Hamid and Sorena; here far apart to be sure
        clip = voice(wav(tmp_path, f"v{level}.wav", level), ref=f"L{level}")
        results.append(lufs_of(mixer, clip, tmp_path))
    assert all(abs(r - LOUD.target_lufs) <= 0.5 for r in results), results
    assert max(results) - min(results) <= 0.5


def test_the_gain_never_pushes_the_true_peak_over_the_ceiling(tmp_path):
    mixer = Mixer(CFG.mix, CFG.seed, LOUD)
    peaky = tmp_path / "peaky.wav"
    import numpy as np

    samples = tone(3.0, 0.02)
    samples[::4410] = 0.9                     # a quiet voice with sharp peaks: the target would need more gain than the ceiling allows
    peaky.write_bytes(wav_bytes(samples))
    clip = voice(str(peaky))
    lufs, peak = mixer.measured(str(peaky))
    assert mixer.voice_gain_db(clip) <= LOUD.true_peak_db - peak + 1e-9 and lufs + mixer.normalisation_db(clip) <= LOUD.target_lufs + 1e-9
    assert float(np.abs(mixer.signal(clip)).max()) <= 1.0


def test_a_role_trim_and_a_tone_offset_come_after_the_normalisation(tmp_path, monkeypatch):
    path = wav(tmp_path, "v.wav", 0.05)
    plain = Mixer(CFG.mix, CFG.seed, LOUD)
    base = plain.voice_gain_db(voice(path))
    monkeypatch.setitem(LOUD.role_trim_db, "a", -2.0)
    assert plain.voice_gain_db(voice(path)) == pytest.approx(base - 2.0)
    assert plain.voice_gain_db(voice(path, tag="[whispers]")) == pytest.approx(base - 2.0 + LOUD.tone_offsets_db["[whispers]"])
    assert LOUD.tone_offsets_db["[whispers]"] < 0 < LOUD.tone_offsets_db["[shouting]"]


def test_without_loudness_settings_the_takes_are_mixed_as_they_are(tmp_path):
    path = wav(tmp_path, "v.wav", 0.05)
    assert Mixer(CFG.mix, CFG.seed).voice_gain_db(voice(path)) == 0.0


def test_the_qa_reports_a_take_that_is_off_the_target_and_names_the_gain(tmp_path):
    mixer = Mixer(CFG.mix, CFG.seed, LOUD)
    timeline = Timeline(clips=[voice(wav(tmp_path, "ok.wav", 0.1), ref="L1"), voice(wav(tmp_path, "quiet.wav", 0.02), ref="L2")])
    found = QualityChecker(mixer, CFG)._loudness(timeline)
    flagged = {f.line_id: f for f in found if f.kind == "take_loudness"}
    ok_lufs = mixer.measured(timeline.clips[0].path)[0]
    assert ("L1" in flagged) == (abs(ok_lufs - LOUD.target_lufs) > LOUD.max_deviation_lu) and "L2" in flagged and "dB" in flagged["L2"].message
    assert not [f for f in found if f.kind == "loudness_not_reached"]


def test_the_qa_reports_a_take_the_peak_ceiling_keeps_from_the_target(tmp_path):
    import numpy as np

    samples = tone(3.0, 0.01)
    samples[::2205] = 0.95
    path = tmp_path / "peaky.wav"
    path.write_bytes(wav_bytes(samples.astype(np.float32)))
    found = QualityChecker(Mixer(CFG.mix, CFG.seed, LOUD), CFG)._loudness(Timeline(clips=[voice(str(path))]))
    assert {f.kind for f in found} >= {"loudness_not_reached"}


def test_the_stored_take_is_not_changed_by_the_mix(tmp_path):
    path = wav(tmp_path, "v.wav", 0.05)
    before = Path(path).read_bytes()
    Mixer(CFG.mix, CFG.seed, LOUD).signal(voice(path))
    assert Path(path).read_bytes() == before


def test_the_loudness_settings_are_in_config_and_voices_and_roles_can_be_trimmed():
    assert -26 <= LOUD.target_lufs <= -14 and 0 < LOUD.max_deviation_lu <= 2 and LOUD.true_peak_db < 0 and set(LOUD.tone_offsets_db) == set(CFG.audio_tags.tags.values())


def test_the_master_gain_brings_a_quiet_master_to_the_target_and_leaves_a_master_on_target(tmp_path):
    mixer = Mixer(CFG.mix, seed=1, loudness=LOUD)
    quiet = tone(5.0, 0.05).astype("float32")
    stereo = np.stack([quiet, quiet], axis=1)
    before = media.measure_samples(stereo, mixer.rate)[0]
    after = media.measure_samples(mixer.master_gain(stereo), mixer.rate)[0]
    assert abs(after - LOUD.target_lufs) < abs(before - LOUD.target_lufs) and after - before == pytest.approx(LOUD.master_gain_max_db, abs=0.1)
    on_target = mixer.master_gain(stereo)
    on_target = mixer.master_gain(on_target * np.float32(10 ** ((LOUD.target_lufs - after) / 20)))
    assert media.measure_samples(on_target, mixer.rate)[0] == pytest.approx(LOUD.target_lufs, abs=0.3)
