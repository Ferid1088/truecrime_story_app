"""The mixer: cuts without a click, ducking only where asked, the room, the pan, the limiter, and a real mp3 comes out."""

import numpy as np
import pytest
from audiodrama_support import RATE, tone, wav_bytes

from app.audiodrama import media
from app.audiodrama.mixer import Mixer, smooth
from app.audiodrama.timeline import Bed, Clip, Timeline
from app.core.ai_config import ai_config

MIX = ai_config.audiodrama_settings().mix


def wav(tmp_path, name, samples):
    path = tmp_path / name
    path.write_bytes(wav_bytes(samples))
    return str(path)


def clip(path, **kw):
    base = dict(track="a", kind="voice", ref="L1", path=path, at=0.0, offset=0.0, length=2.0)
    return Clip(**{**base, **kw})


def rms(x):
    return float(np.sqrt(np.mean(x.astype(np.float64) ** 2)))


def test_a_voice_cut_by_hand_fades_out_and_ends_where_it_was_cut(tmp_path):
    mixer = Mixer(MIX)
    out = mixer.signal(clip(wav(tmp_path, "v.wav", tone(2.0)), cut_after=1.0))
    assert len(out) == pytest.approx(RATE, abs=RATE * 0.01)
    fade = int(MIX.cut_fade_s * RATE)
    assert abs(out[-1]) < 0.01 and rms(out[-fade:]) < rms(out[:fade])


def test_a_duck_turns_the_clip_down_inside_its_window_only_and_with_ramps(tmp_path):
    mixer = Mixer(MIX)
    out = mixer.signal(clip(wav(tmp_path, "v.wav", tone(2.0)), ducks=[(1.0, 2.0, 12.0)]))
    assert rms(out[int(0.1 * RATE):int(0.5 * RATE)]) > 3.5 * rms(out[int(1.5 * RATE):int(1.9 * RATE)])
    step = np.abs(np.diff(smooth(np.r_[np.ones(RATE), np.full(RATE, 0.25)].astype(np.float32), int(MIX.duck_ramp_s * RATE)))).max()
    assert step < 0.01                                 # no jump: the ramp is smooth


def test_distance_makes_a_voice_quieter_and_duller(tmp_path):
    mixer = Mixer(MIX)
    path = wav(tmp_path, "v.wav", tone(1.0, hz=3000))
    near, far = mixer.signal(clip(path)), mixer.signal(clip(path, distance=1.0))
    assert rms(far[:len(near)]) < rms(near) * 0.6


def test_pan_places_a_voice_left_or_right_with_constant_power(tmp_path):
    mixer = Mixer(MIX)
    path = wav(tmp_path, "v.wav", tone(1.0))
    for pan, louder in ((-1.0, 0), (1.0, 1)):
        tl = Timeline(clips=[clip(path, pan=pan)], total=1.0)
        master, _ = mixer.render(tl)
        assert rms(master[:, louder]) > 20 * rms(master[:, 1 - louder])
    center, _ = mixer.render(Timeline(clips=[clip(path, pan=0.0)], total=1.0))
    assert rms(center[:, 0]) == pytest.approx(rms(center[:, 1]), rel=1e-3)
    assert float(np.sqrt(np.mean(center[:RATE, 0] ** 2 + center[:RATE, 1] ** 2))) == pytest.approx(rms(tone(1.0)), rel=0.02)


def test_a_bed_is_turned_down_under_speech_only_when_it_has_a_duck_and_loops_to_its_length(tmp_path):
    mixer = Mixer(MIX)
    bed_path = wav(tmp_path, "b.wav", tone(2.0, 0.3, 90))
    speech = [(5.0, 8.0)]
    ducked = mixer.bed_signal(Bed("C1", bed_path, 0.0, 12.0, 0.0, 10.0, "music"), speech)
    plain = mixer.bed_signal(Bed("C1", bed_path, 0.0, 12.0, 0.0, 0.0, "music"), speech)
    assert len(ducked) >= 12 * RATE                    # a 2 s file runs for 12 s
    assert rms(ducked[int(6 * RATE):int(7 * RATE)]) < 0.4 * rms(plain[int(6 * RATE):int(7 * RATE)])
    assert rms(ducked[int(3 * RATE):int(4 * RATE)]) == pytest.approx(rms(plain[int(3 * RATE):int(4 * RATE)]), rel=0.01)


def test_the_limiter_keeps_the_master_under_the_ceiling_and_leaves_quiet_mixes_alone(tmp_path):
    mixer = Mixer(MIX)
    loud = wav(tmp_path, "l.wav", tone(1.0, 0.9))
    master, report = mixer.render(Timeline(clips=[clip(loud, ref="a"), clip(loud, ref="b"), clip(loud, ref="c")], total=1.0))
    assert np.abs(master).max() <= MIX.limiter_ceiling + 1e-3 and report.peak_before_limit > 1.0 and report.limited_share > 0.5
    quiet, calm = mixer.render(Timeline(clips=[clip(wav(tmp_path, "q.wav", tone(1.0, 0.1)))], total=1.0))
    assert calm.limited_share == 0.0


def test_the_master_becomes_an_mp3_of_the_right_length(tmp_path):
    mixer = Mixer(MIX)
    master, _ = mixer.render(Timeline(clips=[clip(wav(tmp_path, "v.wav", tone(2.0)))], total=2.0))
    out = tmp_path / "out.mp3"
    mixer.export(master, out)
    assert out.stat().st_size > 1000
    assert len(media.decode(out, RATE)) / RATE == pytest.approx(len(master) / RATE, abs=0.15)
