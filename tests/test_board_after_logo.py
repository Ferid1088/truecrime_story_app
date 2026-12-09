"""The detective board never comes before the channel logo sequence (with its music); the subscribe call-to-action keeps out of both."""

from app.core.ai_config import ai_config
from app.documentary.detective_board import board_schedule
from app.documentary.production.script import (
    board_before_logo,
    insert_chapter_cards,
    insert_detective_board_cards,
    logo_sequence_end,
)
from app.engagement.planner import Busy, EngagementPlanner, beats_from_blueprint, busy_stretches

GAP = ai_config.detective_board.min_gap_after_logo_seconds
BLOCK = 16.1


def spans(n=12, length=60.0):
    return [{"beat_id": f"B{i:02d}", "start": (i - 1) * length, "end": i * length} for i in range(1, n + 1)]


def card(i, beat):
    return {"id": f"card{i}", "beat_id": beat, "kind": "event", "title": f"Card {i}", "title_words": 3, "links": []}


def test_a_card_on_the_first_beat_waits_for_the_logo_and_joins_the_next_appearance():
    cards = [card(1, "B01"), card(2, "B04")]
    before = board_schedule(cards, spans())
    assert before[0]["beat_id"] == "B01" and before[0]["start"] == 60.0                    # the old order: the board starts where the cold open ends
    after = board_schedule(cards, spans(), logo_end=60.0 + 30.0)
    assert [a["beat_id"] for a in after] == ["B04"] and after[0]["new_card_ids"] == ["card1", "card2"]
    assert all(a["start"] >= 90.0 + GAP for a in after)


def test_a_board_appearance_after_the_logo_is_unchanged():
    cards = [card(1, "B02"), card(2, "B05")]
    assert board_schedule(cards, spans(), logo_end=90.0) == board_schedule(cards, spans())


def shots_with_cold_open():
    return [{"kind": "picture", "start": 0.0, "end": 60.0, "beat_id": "B01"}, {"kind": "picture", "start": 60.0, "end": 180.0, "beat_id": "B02"},
            {"kind": "picture", "start": 180.0, "end": 400.0, "beat_id": "B03"},
            {"kind": "picture", "start": 400.0, "end": 720.0, "beat_id": "B04"}]


def cold_open_cards():
    return {"cold_open": True, "film_title": "A Title", "intro_seconds": 20.0, "beat_order": ["B01", "B02", "B03", "B04"], "chapters": []}


def test_in_the_film_script_the_board_starts_after_the_logo_sequence_not_over_it():
    sp = [{"beat_id": "B01", "start": 0.0, "end": 60.0}, {"beat_id": "B02", "start": 90.0, "end": 180.0}, {"beat_id": "B03", "start": 180.0, "end": 400.0}, {"beat_id": "B04", "start": 400.0, "end": 720.0}]
    board = {"cards": [card(1, "B01"), card(2, "B03")]}
    old = shots_with_cold_open()
    _, intro = insert_chapter_cards(old, cold_open_cards(), sp, [])
    insert_detective_board_cards(old, board, sp, [], "en")                                  # without the rule
    assert board_before_logo(old, intro)                                                    # the check sees the old order as wrong
    new = shots_with_cold_open()
    _, intro = insert_chapter_cards(new, cold_open_cards(), sp, [])
    placed = insert_detective_board_cards(new, board, sp, [], "en", logo_sequence_end(new, intro))
    assert board_before_logo(new, intro) == []
    assert placed and all(p["start"] >= logo_sequence_end(new, intro) for p in placed)
    first_board = min(s["start"] for s in new if s["kind"] == "detective_board")
    assert max(s["end"] for s in new if s["kind"] == "intro") <= first_board


def test_the_check_names_a_board_that_starts_inside_the_logo_sequence():
    shots = [{"kind": "intro", "start": 60.0, "end": 80.0}, {"kind": "detective_board", "start": 70.0, "end": 90.0}]
    problems = board_before_logo(shots, {"mode": "gap", "start": 60.0, "seconds": 20.0})
    assert len(problems) == 1 and "before the logo sequence" in problems[0]
    assert board_before_logo([{"kind": "detective_board", "start": 5.0, "end": 30.0}], {"mode": "prepend", "seconds": 20.0}) == []


def story(n=30):
    return {"beats": [dict(id=f"B{i:02d}", act_id="a", words=200, purpose="investigation", emotional_load="low", mystery_intensity="low", pause_after="none",
                           opens=[], answers=[], unresolved=[]) for i in range(1, n + 1)]}


def test_the_cta_never_lands_on_the_logo_sequence_or_a_board_appearance():
    beats = beats_from_blueprint(story(), 150.0)
    planner = EngagementPlanner(ai_config.engagement_settings())
    free = planner.plan(beats, "en", BLOCK).moment
    busy = [Busy(free.time - 5.0, free.time + 5.0, "detective board")]
    moved = planner.plan(beats, "en", BLOCK, busy).moment
    assert moved.time != free.time and not any(b.start <= moved.time <= b.end for b in busy)
    assert planner.check(planner.plan(beats, "en", BLOCK), beats, busy)                            # the old plan is refused against the busy stretch
    window_start = ai_config.engagement_settings().window.from_minutes * 60
    assert planner.plan(beats, "en", BLOCK, [Busy(0.0, window_start + 5.0, "logo sequence")]).moment.time > window_start + 5.0


def test_busy_stretches_follow_the_production_schedule():
    beats = beats_from_blueprint(story(), 150.0)
    cards = [card(1, "B03"), card(2, "B09")]
    stretches = busy_stretches(beats, cards, 100.0, GAP)
    assert stretches[0].what == "logo sequence" and stretches[0].end == 100.0 + GAP
    assert [s.what for s in stretches[1:]] == ["detective board"] * len(stretches[1:]) and stretches[1].start == beats[2].end
