"""The Audience Engagement Engine: where the subscribe call-to-actions go, how they enter the timelines and how the card is drawn."""

import asyncio
import json
import subprocess

import numpy as np
import pytest

from app.core.ai_config import ai_config
from app.engagement.overlay import EngagementOverlay, build_card
from app.engagement.planner import Beat, EngagementPlanner, beats_from_blueprint
from app.engagement.timeline import place
from app.engagement.voice import CtaVoice
from app.providers.voice import VoiceRenderResult

CFG = ai_config.engagement_settings()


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
    plan = EngagementPlanner(CFG).plan(beats_of(story(60)), "en")                 # 80 min
    w = CFG.window
    assert w.from_minutes * 60 <= plan.moment.time <= w.to_minutes * 60 and plan.moment.seconds == w.seconds
    short = EngagementPlanner(CFG).plan(beats_of(story(12)), "en")                # 16 min: the window is cut to the film
    assert short.moment is not None and short.moment.time <= short.film_seconds - CFG.min_distance_from_end_seconds
    tiny = EngagementPlanner(CFG).plan(beats_of(story(8)), "en")                  # 10.7 min
    assert tiny.moment is None and "shorter than" in tiny.warnings[0]


def test_widening_stays_inside_its_limits():
    low, high = CFG.window.widen_limits_minutes
    hostile = {i: {"purpose": "reveal"} for i in range(1, 80)}
    plan = EngagementPlanner(CFG).plan(beats_of(story(60, hostile)), "en")
    assert plan.moment is None and "never forced" in plan.warnings[0]
    assert all(low * 60 <= r["time"] <= high * 60 for r in plan.refused)
    only_late = {i: {"purpose": "reveal"} for i in range(1, 80) if i != 50}   # beat 50 ends at 66 min: outside the limits
    assert EngagementPlanner(CFG).plan(beats_of(story(60, only_late)), "en").moment is None
    below = {i: {"purpose": "reveal"} for i in range(1, 80) if i not in (6, 7)}   # beats 6 and 7 end at 8.0 and 9.3 min: below the window
    widened = EngagementPlanner(CFG).plan(beats_of(story(60, below)), "en").moment
    assert widened.after_beat in ("B06", "B07") and any("widened" in w for w in widened.why)
    too_low = {i: {"purpose": "reveal"} for i in range(1, 80) if i not in (4, 5)}  # beats 4 and 5 end at 5.3 and 6.7 min: below the limit
    assert EngagementPlanner(CFG).plan(beats_of(story(60, too_low)), "en").moment is None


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
    plan = EngagementPlanner(CFG).plan(beats_of(raw), "en")
    assert plan.moment.after_beat == "B09" and any("transition" in w for w in plan.moment.why)
    hostile = story(30, {i: {"purpose": "reveal"} for i in range(1, 31)})
    plan = EngagementPlanner(CFG).plan(beats_of(hostile), "en")
    assert plan.moment is None and "never forced" in plan.warnings[0]


def test_the_check_refuses_a_moment_that_the_story_no_longer_allows():
    raw = story(30, {9: {"purpose": "transition"}})
    planner = EngagementPlanner(CFG)
    plan = planner.plan(beats_of(raw), "en")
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


def blocks():
    out, t = [], 0.0
    for beat_no in (1, 2, 3):
        for g in (1, 2):
            out.append({"block_id": f"X_B0{beat_no}_g{g}", "section_id": f"B0{beat_no}.g0{g}", "start": t, "end": t + 10.0})
            t += 10.0
    return out


def moment(time, after):
    from app.engagement.planner import Moment
    return Moment(time, after, 9.0, 1.0, [])


def test_the_spoken_cta_shifts_everything_after_it_and_nothing_overlaps():
    placed = place(blocks(), moment(40.0, "B02"), 10.4, "A", 4.0)
    assert [b["start"] for b in placed.blocks][:4] == [0.0, 10.0, 20.0, 30.0]
    assert placed.item.start == 40.0 and placed.blocks[4]["start"] == pytest.approx(50.4) and placed.blocks[5]["end"] == pytest.approx(70.4)
    assert placed.film_seconds == pytest.approx(70.4) and placed.item.wording_id == "A"


def test_a_short_cta_still_gets_a_window_long_enough_for_the_fades():
    placed = place(blocks(), moment(40.0, "B02"), 2.0, "A", 4.0)
    assert placed.item.end - placed.item.start == 4.0


def test_no_moment_leaves_the_narration_alone():
    placed = place(blocks(), None, 10.0, "A", 4.0)
    assert placed.item is None and [b["start"] for b in placed.blocks] == [b["start"] for b in blocks()]


def test_a_moment_without_a_block_end_is_an_error():
    with pytest.raises(ValueError):
        place(blocks(), moment(5.0, "B09"), 9.0, "A", 4.0)


def test_config_rejects_a_window_outside_its_limits():
    raw = json.loads(CFG.model_dump_json())
    raw["window"]["from_minutes"] = 30.0
    with pytest.raises(ValueError):
        type(CFG).model_validate(raw)


def test_other_languages_wait_for_the_approved_english():
    with pytest.raises(KeyError):
        CFG.wording_for("de")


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
    assert "{brand}" in CFG.wording_for("en").visual.headline and ai_config.channels["en"].name == "ClueVera"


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
    first = asyncio.run(voice.render_async("en", "A", "Hello there."))
    second = asyncio.run(voice.render_async("en", "A", "Hello there."))
    assert provider.calls == 1 and first.paid and not second.paid and first.wav == second.wav
    assert first.seconds == pytest.approx(2.0 + CFG.narrator.lead_silence_s + CFG.narrator.tail_silence_s, abs=0.1)
    asyncio.run(voice.render_async("en", "A", "Another text."))
    assert provider.calls == 2                                      # a changed text is a new take
    assert voice.request("en", "x").voice_id == ai_config.voice.languages["en"].voice_id
