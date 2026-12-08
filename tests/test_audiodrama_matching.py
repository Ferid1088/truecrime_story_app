"""Voice matching: every take goes through a fixed chain (dereverb, pause floor, tone, loudness) before the one room of the scene; the stored takes are never changed; a matched take is a new file named by a hash
of the settings; the voices of a scene end up close in loudness, pause floor and tone. Synthetic voices stand in for the text-to-speech voices; nothing is paid."""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pytest
from audiodrama_support import RATE, wav_bytes

from app.audiodrama import media
from app.audiodrama.matching import (
    STAGES,
    Dereverberator,
    MatchReport,
    PauseExpander,
    TakeMetrics,
    ToneMatcher,
    VoiceMatcher,
    matching_hash,
    spans_to_mask,
    spread,
)
from app.audiodrama.mixer import Mixer
from app.audiodrama.models import Line, Scene, Script, Take
from app.audiodrama.qa import QualityChecker
from app.core.ai_config import ai_config

CFG = ai_config.audiodrama_settings()
S = CFG.matching


def settings(**stages):
    """A copy of the config in which the named stages are switched on or off (`dereverb=False`)."""
    cfg = CFG.model_copy(deep=True)
    cfg.mix.noise_floor_db = -55.0
    cfg.mix.noise_floor_lowpass_hz = 0.0         # the fixture's voices have a flat hiss floor: the shared floor they are matched to is the plain pink one here (the app's own floor is rolled off at the top)
    for name, on in stages.items():
        getattr(cfg.matching, name).enabled = on
    return cfg


def voice_signal(seed: int, bass_db: float, floor_db: float, level: float, bright: float = 0.8, seconds: float = 4.0, f0: float = 120.0) -> np.ndarray:
    """A voice-like signal: syllables of a harmonic stack (more or less bright) with a pause between them, a bass shelf, and a hiss in the pauses (`floor_db` under the speech, -inf: digital silence)."""
    rng = np.random.default_rng(seed)
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    f0 = f0 * rng.uniform(0.97, 1.03)
    stack = sum(np.sin(2 * np.pi * f0 * h * t + rng.uniform(0, 6)) / h ** bright for h in range(1, 40))
    envelope = (np.sin(2 * np.pi * t / 0.5) > -0.2).astype(np.float64)
    envelope = np.convolve(envelope, np.ones(int(0.02 * RATE)) / int(0.02 * RATE), mode="same")
    speech = stack * envelope
    speech = speech / np.sqrt(np.mean(speech ** 2)) * level
    spectrum = np.fft.rfft(speech)
    freq = np.fft.rfftfreq(n, 1 / RATE)
    spectrum[freq < 150] *= 10 ** (bass_db / 20)
    speech = np.fft.irfft(spectrum, n)
    hiss = np.zeros(n) if floor_db == -np.inf else rng.standard_normal(n) * level * 10 ** (floor_db / 20)
    return (speech + hiss).astype(np.float32)


def write_take(tmp_path, name, samples, sounds=None) -> Take:
    path = tmp_path / f"{name}.wav"
    path.write_bytes(wav_bytes(samples))
    if sounds:
        path.with_suffix(".json").write_text(json.dumps({"segments": [{"kind": "sound", "start": a, "end": b} for a, b in sounds]}), encoding="utf-8")
    return Take(name, str(path), [], len(samples) / RATE, name.split("-")[0])


def cast(tmp_path):
    """Three voices of different rooms: a bassy one with a loud hiss, a thin high-passed one in digital silence and a middle one; three takes each."""
    specs = {"A": (6.0, -33.0, 0.03, 0.8), "B": (-8.0, -np.inf, 0.2, 0.95), "C": (0.0, -40.0, 0.08, 0.85)}
    takes = {}
    for voice, (bass, floor, level, bright) in specs.items():
        for k in range(3):
            takes[f"{voice}-{k}"] = write_take(tmp_path, f"{voice}-{k}", voice_signal(hash((voice, k)) % 1000, bass, floor, level, bright))
    return takes


def test_the_stages_run_in_a_fixed_order():
    assert STAGES == ("dereverb", "expander", "tone", "loudness")


def test_the_chain_calls_its_stages_in_that_order(tmp_path, monkeypatch):
    order = []
    matcher = VoiceMatcher(tmp_path / "w", settings(dereverb=True))
    for stage, owner, method in (("dereverb", matcher.dereverb, "process"), ("expander", matcher.expander, "process"), ("tone", matcher.tone, "process")):
        original = getattr(owner, method)
        monkeypatch.setattr(owner, method, lambda x, *a, _o=original, _s=stage, **k: (order.append(_s), _o(x, *a, **k))[1])
    original_measure = media.measure_samples
    monkeypatch.setattr(media, "measure_samples", lambda *a, **k: (order.append("loudness"), original_measure(*a, **k))[1])
    take = write_take(tmp_path, "A-0", voice_signal(1, 0.0, -30.0, 0.1))
    matcher.match({"A-0": take}, set())
    assert [s for i, s in enumerate(order) if s != "loudness" or order[i - 1] != "loudness"] == list(STAGES)


@pytest.mark.parametrize("stage", ["dereverb", "expander", "tone", "loudness"])
def test_a_stage_switched_off_leaves_the_signal_bit_identical(tmp_path, stage):
    x = voice_signal(3, 6.0, -30.0, 0.1)
    cfg = settings(**{stage: False})
    if stage == "dereverb":
        assert np.array_equal(Dereverberator(cfg.matching.dereverb).process(x), x)
    elif stage == "expander":
        assert np.array_equal(PauseExpander(cfg.matching.expander).process(x, RATE), x)
    elif stage == "tone":
        assert np.array_equal(ToneMatcher(cfg.matching.tone).process(x, RATE, np.ones(7)), x)
    else:
        matcher = VoiceMatcher(tmp_path, settings(tone=False, loudness=False))
        assert np.array_equal(matcher.finish(x, np.zeros(7)), x)


def test_with_the_whole_matching_off_the_takes_come_back_as_they_are(tmp_path):
    cfg = CFG.model_copy(deep=True)
    cfg.matching.enabled = False
    takes = cast(tmp_path)
    result = VoiceMatcher(tmp_path / "w", cfg).match(takes, set())
    assert {k: t.path for k, t in result.takes.items()} == {k: t.path for k, t in takes.items()} and not (tmp_path / "w").exists()


def test_voices_with_different_floors_and_tilts_end_inside_the_thresholds(tmp_path):
    takes = cast(tmp_path)
    matcher = VoiceMatcher(tmp_path / "w", settings(tone=True))
    result = matcher.match(takes, set(), with_before=True)
    lines = list(takes)
    before, after = spread(result.report.before, result.report.voice_of, lines), spread(result.report.after, result.report.voice_of, lines)
    limits = S.checks
    assert before["loudness"] > 3 and before["band_0"] > 3 and after["band_0"] < before["band_0"], "the fixture differs before and the tone brings the voices closer"
    assert after["loudness"] <= limits.max_loudness_sd_lu and after["floor"] <= limits.max_floor_sd_db and after["floor"] < before["floor"]
    bands = [k for k in after if k.startswith("band_")]
    assert all(after[k] <= (limits.max_edge_band_sd_db if k in (bands[0], bands[-1]) else limits.max_band_sd_db) for k in bands), after
    assert all(m.zero_share <= limits.max_zero_share for m in result.report.after.values())


def test_the_matched_take_is_a_new_file_and_the_original_is_not_touched(tmp_path):
    takes = cast(tmp_path)
    before = {k: Path(t.path).read_bytes() for k, t in takes.items()}
    result = VoiceMatcher(tmp_path / "w", settings()).match(takes, set())
    assert all(result.takes[k].path != t.path and result.takes[k].path.endswith(".wav") for k, t in takes.items())
    assert {k: Path(t.path).read_bytes() for k, t in takes.items()} == before
    assert all(result.takes[k].words == t.words and result.takes[k].duration == t.duration for k, t in takes.items())
    lengths = {k: len(media.decode(result.takes[k].path, RATE)) for k in takes}
    assert all(abs(lengths[k] - len(media.decode(t.path, RATE))) <= 1 for k, t in takes.items()), "the chain never moves a word"


def test_a_matched_take_is_made_once_and_named_by_the_settings_and_the_take(tmp_path):
    takes = cast(tmp_path)
    first = VoiceMatcher(tmp_path / "w", settings()).match(takes, set())
    stamp = {k: os.path.getmtime(t.path) for k, t in first.takes.items()}
    again = VoiceMatcher(tmp_path / "w", settings()).match(takes, set())
    assert {k: t.path for k, t in again.takes.items()} == {k: t.path for k, t in first.takes.items()}
    assert {k: os.path.getmtime(t.path) for k, t in again.takes.items()} == stamp
    other = settings()
    other.matching.expander.threshold_db_under_peak += 5
    third = VoiceMatcher(tmp_path / "w", other).match(takes, set())
    assert {t.path for t in third.takes.values()}.isdisjoint({t.path for t in first.takes.values()})


def test_the_matching_hash_changes_with_every_setting_that_changes_the_sound():
    base = matching_hash(CFG)
    for change in (lambda c: setattr(c.matching.tone, "keep_character", 0.5), lambda c: setattr(c.matching.expander, "slope", 3.0), lambda c: setattr(c.matching.dereverb, "enabled", True),
                   lambda c: setattr(c.matching.loudness, "enabled", False), lambda c: setattr(c.loudness, "target_lufs", -18.0), lambda c: setattr(c.matching, "enabled", False)):
        cfg = CFG.model_copy(deep=True)
        change(cfg)
        assert matching_hash(cfg) != base
    assert matching_hash(CFG.model_copy(deep=True)) == base


def test_the_voice_that_keeps_character_is_corrected_less():
    tone = ToneMatcher(S.tone)
    profile, target = np.array([-10.0, 8.0, 0, 0, 0, 0, -10.0]), np.zeros(7)
    full, kept = tone.correction(profile, target, 0.0), tone.correction(profile, target, 0.5)
    assert np.allclose(kept, full * 0.5) and abs(full).max() == S.tone.max_correction_db * 1.0 - 0.0 and tone.keep_of("x", False) == S.tone.keep_character
    assert tone.keep_of("x", True) == S.tone.narrator_keep_character > S.tone.keep_character


def test_the_narrator_is_not_part_of_the_casts_target_and_keeps_more_of_himself(tmp_path):
    takes = cast(tmp_path)
    narrator = write_take(tmp_path, "N-0", voice_signal(99, 0.0, -50.0, 0.1, 1.5))
    with_narrator = VoiceMatcher(tmp_path / "w1", settings()).match({**takes, "N-0": narrator}, {"N-0"})
    without = VoiceMatcher(tmp_path / "w2", settings()).match(takes, set())
    assert np.allclose(with_narrator.report.target, without.report.target)
    assert set(with_narrator.report.corrections) == {"A", "B", "C", "N"}


def test_a_sound_of_the_sound_model_inside_a_take_is_never_gated(tmp_path):
    """A breath of the sound model (very quiet) between two words: the expander would gate it as a pause; it is given back unchanged."""
    x = voice_signal(5, 0.0, -45.0, 0.1)
    breath = (np.random.default_rng(1).standard_normal(int(0.4 * RATE)) * 0.0008).astype(np.float32)
    x[int(1.6 * RATE):int(1.6 * RATE) + len(breath)] = breath
    plain, protected = write_take(tmp_path, "A-0", x), write_take(tmp_path, "A-1", x, sounds=[(1.6, 2.0)])
    matcher = VoiceMatcher(tmp_path / "w", settings(tone=False, loudness=False))
    gated, kept = matcher.clean(plain.path)[0], matcher.clean(protected.path)[0]
    inside = slice(int(1.65 * RATE), int(1.95 * RATE))
    original = media.decode(protected.path, RATE)
    assert np.allclose(kept[inside], original[inside], atol=1e-6)
    assert level_of(gated[inside]) < level_of(original[inside]) - 6, "without the protection the same stretch is gated"
    assert VoiceMatcher.sounds_of(protected.path) == [(1.6, 2.0)] and VoiceMatcher.sounds_of(plain.path) == []
    assert spans_to_mask([(1.0, 2.0)], 3 * RATE, RATE, 0.02)[int(1.5 * RATE)] == 1.0


def level_of(x):
    return 20 * np.log10(np.sqrt(np.mean(x.astype(np.float64) ** 2)) + 1e-12)


def test_the_expander_takes_the_pause_floor_out_and_leaves_the_speech_alone():
    x = voice_signal(7, 0.0, -40.0, 0.1)
    out = PauseExpander(S.expander).process(x, RATE)
    pause = slice(int(0.35 * RATE), int(0.45 * RATE))
    loud = slice(int(0.1 * RATE), int(0.2 * RATE))
    assert level_of(out[pause]) < level_of(x[pause]) - 6
    assert level_of(out[loud]) == pytest.approx(level_of(x[loud]), abs=0.5)
    assert len(out) == len(x)


def test_dereverb_takes_late_reverberation_out_between_words_and_keeps_the_length():
    rng = np.random.default_rng(0)
    n = 3 * RATE
    t = np.arange(n) / RATE
    words = (np.sin(2 * np.pi * t / 0.5) > 0.0).astype(np.float64)                      # half a second of noise, half a second of nothing
    dry = (rng.standard_normal(n) * 0.1 * words).astype(np.float32)
    tail_t = np.arange(int(0.6 * RATE)) / RATE
    room = rng.standard_normal(len(tail_t)) * 10 ** (-3 * tail_t / 0.5)
    room[0] = 1.0
    wet = np.convolve(dry, room / np.abs(room).sum() * 3)[:n].astype(np.float32)
    out = Dereverberator(settings(dereverb=True).matching.dereverb).process(wet)
    tail = slice(int(0.55 * RATE), int(0.7 * RATE))             # the room's tail after a burst has ended
    assert len(out) == len(wet) and np.isfinite(out).all()
    assert level_of(out[tail]) < level_of(wet[tail]) - 0.3          # one channel and a short context: a mild effect (measured on real voices: under 1 dB)
    assert np.corrcoef(out, wet)[0, 1] > 0.8, "the speech itself stays"


def test_a_take_too_short_to_analyse_passes_the_dereverb_unchanged():
    short = np.zeros(100, dtype=np.float32)
    assert np.array_equal(Dereverberator(settings(dereverb=True).matching.dereverb).process(short), short)


def test_an_approval_is_void_when_the_matching_changed(tmp_path):
    import asyncio

    from audiodrama_support import FakeGen, FakeSounds, FakeVoices

    from app.audiodrama.agents import InteractionDirector
    from app.audiodrama.parser import ScriptParser
    from app.audiodrama.production import ApprovalRequired, DramaProduction
    from app.audiodrama.studio import SoundStudio, TakeStudio

    text = f"x\nCast\nراوی  Bill {CFG.narrator_voice_id} narrator\n=====\nScene 1 — a\n=====\nراوی\n  یک دو.\n"
    script = ScriptParser().parse(text, "fa")
    production = DramaProduction(tmp_path, TakeStudio(tmp_path, FakeVoices()), SoundStudio(tmp_path, FakeSounds()), InteractionDirector(gen=FakeGen(plan={})))
    asyncio.run(production.prepare(script, tmp_path / "r.review"))
    manifest = json.loads((tmp_path / "r.review" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["matching"] == matching_hash(CFG)
    asyncio.run(production.render(script, tmp_path / "r.mp3", tmp_path / "r.review", approved=True))
    production.cfg = settings()
    production.cfg.matching.tone.keep_character = 0.9
    with pytest.raises(ApprovalRequired, match="matching"):
        asyncio.run(production.render(script, tmp_path / "r2.mp3", tmp_path / "r.review", approved=True))
    stale = {key: value for key, value in manifest.items() if key != "matching"}
    production.cfg = CFG
    with pytest.raises(ApprovalRequired, match="older than the matching"):
        asyncio.run(production.render(script, tmp_path / "r3.mp3", None, approved=True, reviewed=stale))


def report_of(floor: dict[str, float], lufs: dict[str, float], bands: dict[str, list[float]] | None = None, zero: float = 0.0) -> MatchReport:
    bands = bands or {}
    after = {f"L{i}": TakeMetrics(lufs=lufs[v], floor_db=floor[v], zero_share=zero, bands=bands.get(v, [0.0] * 7)) for i, v in enumerate(floor)}
    return MatchReport(after=after, voice_of={f"L{i}": v for i, v in enumerate(floor)})


def test_the_qa_names_a_scene_whose_voices_do_not_share_one_space():
    from app.audiodrama.models import Character

    characters = {v: Character(key=v, voice_id=v) for v in ("a", "b")}
    scene_ = Scene(id="S1", title="s", items=[Line(id="L0", speaker="a", text="x"), Line(id="L1", speaker="b", text="y")])
    script = Script(title="t", characters=characters, scenes=[scene_])
    checker = QualityChecker(Mixer(CFG.mix, CFG.seed, CFG.loudness), settings(tone=True))
    good = report_of({"a": -40.0, "b": -39.0}, {"a": -20.0, "b": -20.2})
    assert checker.matching(script, good) == []
    bad = report_of({"a": -60.0, "b": -40.0}, {"a": -20.0, "b": -26.0}, {"a": [0] * 7, "b": [20, 0, 0, 0, 0, 0, 0]})
    kinds = {f.message.split("differ in ")[1].split(" by")[0] for f in checker.matching(script, bad)}
    assert {"loudness", "floor", "band_0"} <= kinds
    off = QualityChecker(Mixer(CFG.mix, CFG.seed, CFG.loudness), settings(tone=False, expander=False, loudness=False))
    assert off.matching(script, bad) == [], "a metric is only checked where its stage is on"
    zero = report_of({"a": -40.0, "b": -40.0}, {"a": -20.0, "b": -20.0}, zero=0.5)
    assert {f.kind for f in checker.matching(script, zero)} == {"digital_zero_voice"}


def test_the_spread_of_a_scene_needs_two_voices():
    metrics = report_of({"a": -40.0}, {"a": -20.0})
    assert spread(metrics.after, metrics.voice_of, list(metrics.after)) is None
