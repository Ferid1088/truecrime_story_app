"""Space and perspective: a voice differs by distance, occlusion and room, measured on the processed signal (level, spectral centroid, reverb tail), not assumed."""

import numpy as np
import pytest

from app.audiodrama.space import RoomSimulator, spectral_centroid
from app.core.ai_config import ai_config

SPACE = ai_config.audiodrama_settings().space
RATE = 44100


def voice(seconds=1.5, seed=3):
    """Speech-like: noise through a broad band 100 Hz - 7 kHz with a syllable-rate envelope."""
    rng = np.random.default_rng(seed)
    n = int(seconds * RATE)
    spectrum = np.fft.rfft(rng.standard_normal(n))
    freq = np.fft.rfftfreq(n, 1 / RATE)
    spectrum *= ((freq > 100) & (freq < 7000)) / np.sqrt(np.maximum(freq, 100) / 100)
    x = np.fft.irfft(spectrum, n)
    envelope = 0.55 + 0.45 * np.sin(2 * np.pi * 4 * np.arange(n) / RATE)
    return (x * envelope / np.abs(x).max() * 0.5).astype(np.float32)


def rms(x):
    return float(np.sqrt(np.mean(np.square(x))))


def centroid_and_level(perspective, space="small_room"):
    x = voice()
    out = RoomSimulator(SPACE, RATE).process(x, perspective, space, 0.0)
    head = out[:len(x)].mean(axis=1)
    return spectral_centroid(head, RATE), 20 * np.log10(rms(head) / rms(x))


def test_the_further_the_voice_the_quieter_and_the_duller():
    rows = {p: centroid_and_level(p) for p in ("close", "mid", "far", "very_far")}
    levels = [rows[p][1] for p in ("close", "mid", "far", "very_far")]
    centroids = [rows[p][0] for p in ("mid", "far", "very_far")]          # the proximity boost of the lows makes the close voice's centre lower, not brighter
    assert levels == sorted(levels, reverse=True) and levels[0] - levels[-1] > 6
    assert centroids == sorted(centroids, reverse=True) and centroids[0] - centroids[-1] > SPACE.checks.min_centroid_gap_hz


@pytest.mark.parametrize("occluded", ["door", "next_room", "blanket", "paper"])
def test_a_voice_behind_something_is_far_duller_and_quieter_than_a_close_one(occluded):
    close, covered = centroid_and_level("close"), centroid_and_level(occluded)
    assert close[0] - covered[0] > 2 * SPACE.checks.min_centroid_gap_hz and close[1] - covered[1] > SPACE.checks.min_level_gap_db


def test_a_phone_voice_has_no_energy_outside_its_band_and_a_close_voice_has():
    x = voice()
    phone = RoomSimulator(SPACE, RATE).process(x, "phone", "small_room", 0.0)[:len(x), 0]
    close = RoomSimulator(SPACE, RATE).process(x, "close", "small_room", 0.0)[:len(x), 0]
    freq = np.fft.rfftfreq(len(x), 1 / RATE)

    def share(signal, low, high):
        spectrum = np.abs(np.fft.rfft(signal)) ** 2
        return spectrum[(freq >= low) & (freq < high)].sum() / spectrum.sum()

    assert share(phone, 0, 200) + share(phone, 5000, 20000) < 0.03 < share(close, 0, 200) + share(close, 5000, 20000)


def test_a_room_leaves_a_reverb_tail_that_is_longer_in_a_hall_and_none_outdoors_or_in_narration():
    x = voice(1.0)

    def tail(perspective, space):
        out = RoomSimulator(SPACE, RATE).process(x, perspective, space, 0.0)
        after = out[len(x) + int(0.05 * RATE):len(x) + int(0.30 * RATE)]
        return rms(after) / rms(out[:len(x)]) if len(after) else 0.0

    assert tail("mid", "courtroom") > tail("mid", "small_room") * 1.5 and tail("mid", "courtroom") > 0.01
    assert tail("narration", "courtroom") == 0.0 and tail("mid", "outdoors") < tail("mid", "courtroom") * 0.2


def test_a_distant_voice_is_more_reverberant_than_a_near_one_because_the_room_stays_where_it_is():
    x = voice(1.0)

    def drr(perspective):
        out = RoomSimulator(SPACE, RATE).process(x, perspective, "corridor", 0.0)
        return rms(out[len(x):]) / rms(out[:len(x)])

    assert drr("far") > drr("close") * 2


def test_a_very_close_voice_has_more_low_end_than_a_distant_one():
    x = voice()
    freq = np.fft.rfftfreq(len(x), 1 / RATE)

    def lows(perspective):
        out = RoomSimulator(SPACE, RATE).process(x, perspective, "small_room", 0.0)[:len(x), 0]
        spectrum = np.abs(np.fft.rfft(out)) ** 2
        return spectrum[(freq > 60) & (freq < 250)].sum() / spectrum.sum()

    assert lows("intimate") > lows("mid") * 1.15


def test_pan_moves_the_dry_voice_and_the_room_stays_in_both_ears():
    x = voice()
    out = RoomSimulator(SPACE, RATE).process(x, "mid", "small_room", -1.0)
    assert rms(out[:len(x), 0]) > 3 * rms(out[:len(x), 1]) and rms(out[len(x):, 1]) > 0


def test_the_same_scene_and_seed_always_sound_the_same():
    x = voice()
    a = RoomSimulator(SPACE, RATE, seed=1).process(x, "door", "corridor", 0.2)
    b = RoomSimulator(SPACE, RATE, seed=1).process(x, "door", "corridor", 0.2)
    assert np.array_equal(a, b)


def test_every_scene_gets_the_room_tone_of_its_own_space_under_it_turned_down_under_speech(tmp_path):
    import asyncio

    from audiodrama_support import FakeGen, FakeSounds, FakeVoices

    from app.audiodrama.agents import InteractionDirector
    from app.audiodrama.parser import ScriptParser
    from app.audiodrama.production import DramaProduction
    from app.audiodrama.studio import SoundStudio, TakeStudio

    bill = ai_config.audiodrama_settings().narrator_voice_id
    text = (f"x\nCast\nراوی  Bill {bill} narrator\n=====\nScene 1 — a\n=====\n(space: kitchen)\nراوی\n  یک دو.\n"
            "=====\nScene 2 — b\n=====\nراوی\n  سه چهار.\n")
    script, sounds = ScriptParser().parse(text, "fa"), FakeSounds()
    p = DramaProduction(tmp_path, TakeStudio(tmp_path, FakeVoices()), SoundStudio(tmp_path, sounds), InteractionDirector(gen=FakeGen(plan={})))
    asyncio.run(p.prepare(script, tmp_path / "r.review"))
    result = asyncio.run(p.render(script, tmp_path / "r.mp3", tmp_path / "r.review", approved=True))
    rooms = [b for b in result.timeline.beds if b.kind == "room"]
    assert [b.cue_id for b in rooms] == ["room:S1", "room:S2"] and rooms[0].start < rooms[1].start and all(b.duck_db == ai_config.audiodrama_settings().sound.duck.db for b in rooms)
    assert {s[0] for s in sounds.prompts} == {SPACE.spaces["kitchen"].bed_prompt, SPACE.spaces["small_room"].bed_prompt}
