"""The Audience Engagement Engine: where the subscribe call-to-actions go, how they enter the timelines and how the card is drawn."""

import asyncio
import json
import subprocess

import numpy as np
import pytest

from app.core.ai_config import ai_config
from app.engagement.overlay import EngagementOverlay, build_card
from app.engagement.planner import Beat, EngagementPlanner, beats_from_blueprint
from app.engagement.voice import CtaVoice
from app.providers.voice import VoiceRenderResult

CFG = ai_config.engagement_settings()
BLOCK = 16.1          # seconds of the block: page turn, voice, 3 s of silence, page turn


def beat(i, words=200, purpose="investigation", emotion="low", mystery="low", pause="none", opens=(), act="a1", cue=None, answers=()):
    return Beat(f"B{i:02d}", act, words, purpose, emotion, mystery, pause, list(opens), list(answers), [], f"beat {i}", cue)


def story(n=30, special=None):
    special = special or {}
    raw = {"beats": []}
    for i in range(1, n + 1):
        kw = dict(id=f"B{i:02d}", act_id="a1", words=200, purpose="investigation", emotional_load="low", mystery_intensity="low", pause_after="none",
                  opens=[], answers=[], unresolved=[])
        kw.update(special.get(i, {}))
        raw["beats"].append(kw)
    return raw


def beats_of(raw):
    return beats_from_blueprint(raw, 150.0)


def test_one_cta_in_the_window_and_none_for_a_short_film():
    plan = EngagementPlanner(CFG).plan(beats_of(story(60)), "en", BLOCK)                 # 80 min
    w = CFG.window
    assert w.from_minutes * 60 <= plan.moment.time <= w.to_minutes * 60 and plan.moment.seconds == BLOCK
    assert plan.moment.start + BLOCK <= w.to_minutes * 60                       # the whole block, silence included, ends inside minute 20
    short = EngagementPlanner(CFG).plan(beats_of(story(12)), "en", BLOCK)                # 16 min: the window is cut to the film
    assert short.moment is not None and short.moment.time <= short.film_seconds - CFG.min_distance_from_end_seconds
    tiny = EngagementPlanner(CFG).plan(beats_of(story(8)), "en", BLOCK)                  # 10.7 min
    assert tiny.moment is None and "shorter than" in tiny.warnings[0]


def test_widening_stays_inside_its_limits():
    low, high = CFG.window.widen_limits_minutes
    hostile = {i: {"purpose": "reveal"} for i in range(1, 80)}
    plan = EngagementPlanner(CFG).plan(beats_of(story(60, hostile)), "en", BLOCK)
    assert plan.moment is None and "never forced" in plan.warnings[0]
    assert all(low * 60 <= r["time"] <= high * 60 for r in plan.refused)
    only_late = {i: {"purpose": "reveal"} for i in range(1, 80) if i != 50}   # beat 50 ends at 66 min: outside the limits
    assert EngagementPlanner(CFG).plan(beats_of(story(60, only_late)), "en", BLOCK).moment is None
    below = {i: {"purpose": "reveal"} for i in range(1, 80) if i not in (6, 7)}   # beats 6 and 7 end at 8.0 and 9.3 min: below the window
    widened = EngagementPlanner(CFG).plan(beats_of(story(60, below)), "en", BLOCK).moment
    assert widened.after_beat in ("B06", "B07") and any("widened" in w for w in widened.why)
    too_low = {i: {"purpose": "reveal"} for i in range(1, 80) if i not in (4, 5)}  # beats 4 and 5 end at 5.3 and 6.7 min: below the limit
    assert EngagementPlanner(CFG).plan(beats_of(story(60, too_low)), "en", BLOCK).moment is None


@pytest.mark.parametrize("before,after,reason", [
    ({"purpose": "reveal"}, {}, "reveal"),
    ({"purpose": "timeline"}, {}, "timeline"),
    ({}, {"purpose": "reveal"}, "reveal"),
    ({}, {"purpose": "timeline"}, "timeline"),
    ({"pause_after": "dramatic"}, {}, "pause"),
    ({"pause_after": "silence"}, {}, "pause"),
    ({"mystery_intensity": "high", "opens": ["Q1"]}, {}, "cliffhanger"),
    ({"emotional_load": "high"}, {}, "emotional"),
])
def test_refuses_tension_cliffs_time_jumps_emotion_and_pauses(before, after, reason):
    raw = story(3, {1: before, 2: after})
    b = beats_of(raw)
    why = EngagementPlanner(CFG).refusal(b[0], b[1])
    assert why and reason in why


def test_a_tension_peak_is_refused():
    peak = beats_of(story(3, {1: {"emotional_load": "medium", "mystery_intensity": "high"}}))
    assert "tension peak" in EngagementPlanner(CFG).refusal(peak[0], peak[1])


def test_the_best_line_is_a_natural_transition_and_a_refusing_story_leaves_the_slot_out():
    raw = story(30, {9: {"purpose": "transition"}})
    plan = EngagementPlanner(CFG).plan(beats_of(raw), "en", BLOCK)
    assert plan.moment.after_beat == "B09" and any("transition" in w for w in plan.moment.why)
    hostile = story(30, {i: {"purpose": "reveal"} for i in range(1, 31)})
    plan = EngagementPlanner(CFG).plan(beats_of(hostile), "en", BLOCK)
    assert plan.moment is None and "never forced" in plan.warnings[0]


def test_the_check_refuses_a_moment_that_the_story_no_longer_allows():
    raw = story(30, {9: {"purpose": "transition"}})
    planner = EngagementPlanner(CFG)
    plan = planner.plan(beats_of(raw), "en", BLOCK)
    assert planner.check(plan, beats_of(raw)) == []
    changed = story(30, {9: {"purpose": "reveal"}})
    assert any("reveal" in p for p in planner.check(plan, beats_of(changed)))


def test_a_chapter_break_in_the_audio_plan_scores_higher():
    b = beats_from_blueprint(story(30), 150.0, cues={"B09": "chapter_break"})
    planner = EngagementPlanner(CFG)
    plain = planner.score(b[7], b[8], 0.5)[0]
    cued = planner.score(b[8], b[9], 0.5)[0]
    assert cued - plain == pytest.approx(CFG.rules.score.chapter_cue)


def test_beat_times_come_from_the_timeline_when_it_exists():
    b = beats_from_blueprint(story(2), 150.0, timeline={"B01": (0.0, 10.0), "B02": (12.0, 30.0)})
    assert (b[1].start, b[1].end) == (12.0, 30.0)


def test_config_rejects_a_window_outside_its_limits():
    raw = json.loads(CFG.model_dump_json())
    raw["window"]["from_minutes"] = 30.0
    with pytest.raises(ValueError):
        type(CFG).model_validate(raw)


def test_every_language_has_an_approved_wording_with_its_channel_name_and_persian_has_none():
    en = CFG.wording_for("en")
    assert en.status == "approved" and en.text.startswith("We make these films slowly, and with care.") and "ClueVera" in en.text
    assert CFG.usable_wording("en") is en
    others = {code: w for code, w in CFG.wording.items() if code != "en"}
    assert others and all(w.status == "approved" and ai_config.channels[code].name in w.text and w.headline.count("{brand}") == 1
                          for code, w in others.items())
    assert all(CFG.usable_wording(code) is w for code, w in others.items())
    with pytest.raises(KeyError):
        CFG.wording_for("fa")


def test_a_derived_text_the_owner_has_not_checked_is_never_used(monkeypatch):
    derived = CFG.wording_for("de").model_copy(update={"status": "derived_pending_owner_check"})
    monkeypatch.setitem(CFG.wording, "de", derived)
    assert CFG.allow_unapproved_wording is False and CFG.usable_wording("de") is None


def test_overlay_is_invisible_outside_its_window_and_fades_slowly():
    frame = np.full((1080, 1920, 3), 90, np.uint8)
    o = EngagementOverlay({"language": "en", "engagement": {"windows": [{"start": 10.0, "end": 18.0}]}}, 1920, 1080)
    assert o.apply(frame, 9.9) is frame and o.apply(frame, 18.0) is frame
    assert o.fade(10.0, 10.0, 18.0) == 0.0 and 0.0 < o.fade(10.7, 10.0, 18.0) < 1.0 and o.fade(14.0, 10.0, 18.0) == 1.0
    changed = lambda t: int((o.apply(frame, t) != frame).any(axis=2).sum())      # noqa: E731
    assert changed(10.1) < changed(12.0)
    x0, y0, x1, y1 = o.card.box
    out = o.apply(frame, 14.0)
    outside = np.ones(frame.shape[:2], bool)
    outside[max(y0 - 300, 0):y1 + 300, max(x0 - 300, 0):x1 + 300] = False
    assert (out[outside] == frame[outside]).all()                  # the pictures elsewhere are not touched


def test_card_text_is_large_and_the_brand_is_the_channels():
    card = build_card("en", 1920, 1080)
    assert card.box[2] - card.box[0] > 1920 * 0.3 and card.box[0] >= 0 and card.box[2] <= 1920
    assert CFG.animation.headline_height_fraction * 1080 >= 56          # large enough for a television
    assert "{brand}" in CFG.wording_for("en").headline and ai_config.channels["en"].name == "ClueVera"


class FakeProvider:
    def __init__(self, mp3: bytes):
        self.mp3, self.calls = mp3, 0

    async def synthesize(self, req):
        self.calls += 1
        return VoiceRenderResult(audio=self.mp3, audio_format="mp3", characters=[], char_starts=[], char_ends=[], provider="fake",
                                 model_id=req.model_id, voice_id=req.voice_id, request_id="r1", character_cost=len(req.text))


def test_the_spoken_cta_is_paid_once_and_then_read_from_disk(tmp_path, monkeypatch):
    mp3 = tmp_path / "tone.mp3"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=2", str(mp3)], check=True)
    provider = FakeProvider(mp3.read_bytes())
    voice = CtaVoice(provider)
    monkeypatch.setattr(voice.cfg.narrator, "cache_dir", str(tmp_path / "cache"))
    first = asyncio.run(voice.render_async("en", "Hello there."))
    second = asyncio.run(voice.render_async("en", "Hello there."))
    assert provider.calls == 1 and first.paid and not second.paid and first.wav == second.wav
    assert first.seconds == pytest.approx(2.0 + CFG.narrator.lead_silence_s + CFG.narrator.tail_silence_s, abs=0.1)
    asyncio.run(voice.render_async("en", "Another text."))
    assert provider.calls == 2                                      # a changed text is a new take
    assert voice.request("en", "x").voice_id == ai_config.voice.languages["en"].voice_id


def test_two_shorts_asking_for_the_same_cta_never_read_a_half_written_take(tmp_path, monkeypatch):
    """The bug: Shorts of one language made their call-to-action at once and one read the wav the other was still writing ("ffprobe failed: Invalid data"). The take is made in a private folder and moved in whole."""
    import threading

    from app.documentary import audio as A

    mp3 = tmp_path / "tone.mp3"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=2", str(mp3)], check=True)
    voice = CtaVoice(FakeProvider(mp3.read_bytes()))
    monkeypatch.setattr(voice.cfg.narrator, "cache_dir", str(tmp_path / "cache"))
    written = []
    real = A.normalize_loudness
    monkeypatch.setattr(A, "normalize_loudness", lambda src, dst, *a, **k: (written.append(dst), real(src, dst, *a, **k))[1])
    results = []
    threads = [threading.Thread(target=lambda: results.append(asyncio.run(voice.render_async("en", "Hello there.")))) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    final = voice.cache_dir("en") / f"cta__{voice.key(voice.request('en', 'Hello there.'))}.wav"
    assert len(results) == 2 and all(r.wav == final for r in results)
    assert written and all(path != final for path in written)          # nobody writes the shared file in place
    assert A.probe_duration(final) == pytest.approx(2.0 + CFG.narrator.lead_silence_s + CFG.narrator.tail_silence_s, abs=0.1)


# --- the voice stage -------------------------------------------------------------------------------------------------------------------

class FakeMaker:
    def __init__(self, seconds=BLOCK, active=12.5):
        from pathlib import Path

        from app.engagement.block import BlockAudio
        self.audio, self.calls = BlockAudio(Path("/block.wav"), seconds, active, 0.7, 11.5, 70, 0.0068), 0

    async def make(self, language):
        self.calls += 1
        return self.audio


def narration(beats=30):
    """Two blocks per beat, 40 s each, a 1.2 s pause after each block: the structures the voice stage has built before it concatenates."""
    blocks, words, sentences, spans, pieces, after, t = [], [], [], {}, [], [], 0.0
    for beat in range(1, beats + 1):
        for g in (1, 2):
            blocks.append({"block_id": f"EN_B{beat:02d}_g0{g}", "section_id": f"B{beat:02d}.g0{g}", "start": t, "end": t + 40.0, "pause_after_ms": 1200})
            words.append({"start": t + 1.0, "end": t + 1.5})
            sentences.append({"start": t, "end": t + 40.0})
            pieces += [f"b{beat}{g}.wav", "gap.wav"]
            after.append(len(pieces))
            spans.setdefault(f"B{beat:02d}", {"beat_id": f"B{beat:02d}", "start": t, "end": 0.0})["end"] = t + 40.0
            t += 41.2
    return blocks, words, sentences, spans, pieces, after


PAUSES = {f"B{n:02d}": 1.2 for n in range(1, 31)}


def run_stage(monkeypatch, language="en", maker=None, blueprint=True, narr=None):
    from app.engagement import stage
    blocks, words, sentences, spans, pieces, after = narr or narration()
    raw = story_raw()
    raw["beats"] = [b for b in raw["beats"] if b["id"] in spans]
    story = stage.StoryMap(beats_from_blueprint(raw, 150.0, pauses_seconds=PAUSES, timeline={f"B{n:02d}": (s["start"], s["end"]) for n, s in enumerate(spans.values(), 1)}), [], 7)
    monkeypatch.setattr(stage, "story_map", lambda *a: story if blueprint else None)
    monkeypatch.setattr(stage, "logo_end_after_cold_open", lambda *a: None)
    maker = maker or FakeMaker()
    info = asyncio.run(stage.EngagementStage(object(), maker).insert(language=language, story_version_id=1, pieces=pieces, after_block=after, timeline_blocks=blocks,
                                                                     words=words, sentences=sentences, beat_spans=spans, sample_rate=44100))
    return info, blocks, words, sentences, spans, pieces


def story_raw():
    raw = story(30)
    for b in raw["beats"]:
        b["words"] = 400
    return raw


def test_the_voice_stage_splices_the_cta_after_the_pause_and_moves_everything_after_it(monkeypatch):
    before = narration()
    info, blocks, words, sentences, spans, pieces = run_stage(monkeypatch)
    assert info["placed"] and info["start"] >= 600 and info["start"] + BLOCK <= 1200 and info["block_seconds"] == BLOCK and info["silence_after_voice_seconds"] == 3.0
    index = next(i for i, b in enumerate(blocks) if b["block_id"] == info["after_block"])
    old = before[0]
    assert blocks[index]["end"] == old[index]["end"] and info["start"] == pytest.approx(old[index]["end"] + 1.2)
    assert blocks[index + 1]["start"] == pytest.approx(old[index + 1]["start"] + BLOCK) and blocks[-1]["end"] == pytest.approx(old[-1]["end"] + BLOCK)
    assert all(b["start"] == o["start"] for b, o in zip(blocks[:index + 1], old[:index + 1], strict=True))
    assert words[-1]["end"] == pytest.approx(before[1][-1]["end"] + BLOCK) and sentences[0]["start"] == 0.0
    assert pieces.index("/block.wav") == before[5][index]                                      # after the block and its pause, before the next block
    assert len(pieces) == len(before[4]) + 1 and info["end"] - info["start"] == 12.5          # the card stops after the last spoken word (and its fade), not with the silence or the closing page turn


def test_a_language_without_an_approved_wording_or_a_story_map_or_a_pilot_gets_none(monkeypatch):
    maker = FakeMaker()
    monkeypatch.setitem(CFG.wording, "de", CFG.wording_for("de").model_copy(update={"status": "derived_pending_owner_check"}))
    info, *_ = run_stage(monkeypatch, language="de", maker=maker)
    assert not info["placed"] and "approved" in info["why"] and maker.calls == 0
    info, blocks, *_ = run_stage(monkeypatch, blueprint=False)
    assert not info["placed"] and "blueprint" in info["why"]
    assert blocks[-1]["end"] == narration()[0][-1]["end"]


def test_a_short_film_is_left_alone(monkeypatch):
    blocks, words, sentences, spans, pieces, after = narration(beats=8)
    info, out, *_ = run_stage(monkeypatch, narr=(blocks, words, sentences, spans, pieces, after))
    assert not info["placed"] and "shorter than" in info["why"]


def test_the_script_carries_the_window_for_the_renderer():
    from app.engagement.stage import engagement_windows
    assert engagement_windows({"engagement": {"placed": True, "start": 757.5, "end": 768.9}}) == {"windows": [{"start": 757.5, "end": 768.9}]}
    assert engagement_windows({"engagement": {"placed": False, "why": "x"}}) == {"windows": []} and engagement_windows({}) == {"windows": []}


def test_the_card_window_moves_with_the_opening_block_and_the_host_opening():
    from app.documentary.production import host_timeline as HT
    from app.documentary.production import opening_timeline as OT
    rows = [{"start": 100.0, "end": 111.4}]
    HT._shift(rows, 0.0, 30.0)
    OT._shift(rows, 0.0, 50.0)
    assert rows == [{"start": 180.0, "end": 191.4}]


def test_the_pictures_of_the_beat_are_held_through_the_cta(monkeypatch):
    from app.documentary.mvp.direct import beat_windows
    info, blocks, words, sentences, spans, pieces = run_stage(monkeypatch)
    manifest = {"duration_seconds": blocks[-1]["end"], "timeline": {"blocks": blocks, "beats": sorted(spans.values(), key=lambda b: b["start"]), "sentences": sentences}}
    windows = beat_windows(manifest)
    k = next(i for i, w in enumerate(windows) if w["beat_id"] == info["after_beat"])
    assert windows[k]["end"] == windows[k + 1]["start"] and windows[k]["start"] < info["start"] and windows[k]["end"] >= info["end"] - 1.0


def test_the_spoken_cta_is_a_sentence_of_the_narration_so_the_subtitles_show_it(monkeypatch):
    info, _blocks, _words, sentences, _spans, _pieces = run_stage(monkeypatch)
    cta = [s for s in sentences if s.get("block_id") == "cta"]
    assert len(cta) == 1 and cta[0]["start"] == pytest.approx(info["start"] + 0.7) and cta[0]["end"] == pytest.approx(info["start"] + 11.5) and cta[0]["display"] == info["text"]
    assert [s["start"] for s in sentences] == sorted(s["start"] for s in sentences)


def test_the_whole_block_must_fit_inside_the_window_else_the_window_widens():
    only_14 = {i: {"purpose": "reveal"} for i in range(1, 80) if i not in (14, 15)}
    plan = EngagementPlanner(CFG).plan(beats_of(story(60, only_14)), "en", BLOCK)
    assert plan.moment.after_beat == "B14" and plan.moment.start + BLOCK <= 1200 and not any("widened" in w for w in plan.moment.why)
    only_15 = {i: {"purpose": "reveal"} for i in range(1, 80) if i not in (15, 16)}      # beat 15 ends at minute 20: the block would end after it
    late = EngagementPlanner(CFG).plan(beats_of(story(60, only_15)), "en", BLOCK).moment
    assert late.after_beat == "B15" and any("widened" in w for w in late.why) and late.start + BLOCK > 1200


def tone(path, seconds, hz=220, volume=0.3):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency={hz}:duration={seconds}", "-af", f"volume={volume}", "-ac", "1", "-ar", "44100", str(path)], check=True)
    return path


def test_the_block_is_page_turn_voice_three_seconds_of_silence_page_turn(tmp_path):
    from app.documentary import audio as A
    from app.engagement.block import CtaBlockMaker
    from app.engagement.sound import PageTurnSound
    from app.engagement.voice import SpokenCta
    page, speech = tone(tmp_path / "page.wav", 0.5, 2000, 0.1), tone(tmp_path / "speech.wav", 4.0)

    class Voice:
        def cache_dir(self, language):
            return tmp_path / language

        async def render_async(self, language, text=None):
            return SpokenCta(language, "t", speech, speech, 4.0, 10, paid=False)

    class Sounds:
        async def ensure_async(self):
            return PageTurnSound(page, 0.5, False, 0.0)

    block = asyncio.run(CtaBlockMaker(Voice(), Sounds()).make("en"))
    assert block.seconds == pytest.approx(0.5 + 4.0 + 0.5 + CFG.block.silence_after_voice_seconds, abs=0.02)
    assert block.active_seconds == pytest.approx(0.5 + 4.0 - CFG.narrator.tail_silence_s + CFG.animation.fade_out_seconds)         # the card stays to the last word, then fades out
    assert block.speech_end == pytest.approx(0.5 + 4.0 - CFG.narrator.tail_silence_s) and block.speech_start == pytest.approx(0.5 + CFG.narrator.lead_silence_s)
    x = A.decode_f32(block.wav, 44100)
    rms = lambda a, b: float(np.sqrt((x[int(a * 44100):int(b * 44100)] ** 2).mean()))      # noqa: E731
    silence = CFG.block.silence_after_voice_seconds
    assert rms(0.05, 0.45) > 0.003 and rms(0.6, 4.4) > 0.01                                    # page turn, voice
    assert rms(4.55, 4.5 + silence - 0.05) < 1e-4                                              # then 3 s of silence
    assert rms(4.5 + silence + 0.05, block.seconds - 0.05) > 0.003                             # then the closing page turn, the very end of the block
    assert abs(x).max() < 1.0


def test_the_page_turn_is_made_once_cut_and_levelled_below_the_narration(tmp_path, monkeypatch):
    from app.documentary import audio as A
    from app.engagement.sound import PageTurnMaker
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "anoisesrc=d=0.6:c=pink:a=0.5", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-filter_complex",
                    "[1:a]atrim=0:0.5[s];[s][0:a]concat=n=2:v=0:a=1[o]", "-map", "[o]", "-t", "1.1", str(tmp_path / "raw.mp3")], check=True)

    class Provider:
        calls = 0

        async def generate(self, prompt, seconds, loop, prompt_influence, model_id=None):
            Provider.calls += 1
            return (tmp_path / "raw.mp3").read_bytes(), 17

    maker = PageTurnMaker(Provider())
    monkeypatch.setattr(maker.cfg.block.page_turn, "cache_dir", str(tmp_path / "sounds"))
    first, second = maker.ensure(), maker.ensure()
    assert Provider.calls == 1 and first.paid and not second.paid and first.wav == second.wav
    p = CFG.block.page_turn
    m = A.measure_loudness(first.wav, p.target_lufs, p.true_peak_db, p.lra)
    assert m["integrated_lufs"] == pytest.approx(p.target_lufs, abs=1.0) and m["true_peak_db"] <= p.true_peak_db + 0.3
    assert p.target_lufs < ai_config.loudness.narration_target_lufs                              # softer than the voice
    assert 0.5 < first.seconds < 0.8                                                             # the silence after the sound is cut away
