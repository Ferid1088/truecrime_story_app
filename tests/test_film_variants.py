"""The two film variants (owner order 2026-12-12): "with_opening" (hook, logo, film) and "story_only" (the film starts with its story), chosen in Autopilot2 (default: story only); the music of
both variants plays twice as long as before, except the music at the film's end."""

from __future__ import annotations

import asyncio
import json
import uuid

import pytest
from conftest import _delete_case_tree

from app.autopilot import service as SV
from app.autopilot2.service import Autopilot2, Autopilot2Error, Submission
from app.core.ai_config import ai_config
from app.db.models import Case
from app.documentary import film_variant as FV
from app.documentary import opening_media as OM
from app.documentary.production import opening_timeline as OT
from test_autopilot2 import TEXT, Facts


def case_with(variant: str | None) -> Case:
    return Case(film_variant=variant) if variant else Case()


def test_a_case_without_a_choice_keeps_the_opening_and_story_only_has_none():
    assert FV.variant_of(Case()) == FV.WITH_OPENING or FV.variant_of(Case(film_variant=None)) == FV.WITH_OPENING
    assert FV.has_opening(case_with("with_opening")) and not FV.has_opening(case_with("story_only"))


def test_the_configured_variants_are_the_two_and_the_default_is_the_film_without_hook_and_logo():
    cfg = ai_config.autopilot2
    assert [v["key"] for v in cfg.film_variants] == list(FV.VARIANTS) and cfg.default_film_variant == FV.STORY_ONLY


def test_the_logo_at_the_start_is_left_out_of_a_story_only_film(db_session, monkeypatch):
    case = Case(canonical_title="x", slug=f"x-{uuid.uuid4().hex[:8]}", language="en", aliases_json="[]", people_json="[]", film_variant="story_only")
    db_session.add(case)
    db_session.commit()
    try:
        assert FV.logo_seconds(db_session, case.id, "en") is None
        case.film_variant = "with_opening"
        db_session.commit()
        monkeypatch.setattr("app.documentary.intros.intro_seconds", lambda language: 6.0)
        assert FV.logo_seconds(db_session, case.id, "en") == 6.0
    finally:
        db_session.rollback()
        _delete_case_tree(db_session, case.id)


def test_a_story_only_case_has_no_opening_block_in_its_film(db_session):
    case = Case(canonical_title="x", slug=f"x-{uuid.uuid4().hex[:8]}", language="en", aliases_json="[]", people_json="[]", film_variant="story_only")
    db_session.add(case)
    db_session.commit()
    try:
        assert OT.opening_item(db_session, case.id, "en") is None
    finally:
        db_session.rollback()
        _delete_case_tree(db_session, case.id)


@pytest.fixture
def launched(monkeypatch):
    ids = []
    monkeypatch.setattr(SV, "launch", ids.append)
    monkeypatch.setattr(SV, "estimate_for_case", lambda db, case, languages: {"languages": languages})
    return ids


@pytest.fixture
def made(db_session):
    cases = []
    yield cases
    db_session.rollback()
    for case_id in cases:
        _delete_case_tree(db_session, case_id)


def submission(**more) -> Submission:
    return Submission(**{"title": f"Murder of Frances {uuid.uuid4().hex[:6]}", "resolution_status": "SOLVED", "story": TEXT, "start": False, **more})


@pytest.mark.parametrize("chosen,expected", [(None, "story_only"), ("with_opening", "with_opening"), ("story_only", "story_only")])
def test_autopilot2_stores_the_chosen_variant_and_takes_story_only_when_none_is_chosen(db_session, launched, made, chosen, expected):
    out = asyncio.run(Autopilot2(db_session, Facts()).submit(submission(film_variant=chosen)))
    made.append(out["case_id"])
    assert db_session.get(Case, out["case_id"]).film_variant == expected and out["case"]["film_variant"] == expected


def test_a_variant_that_does_not_exist_is_refused(db_session):
    with pytest.raises(Autopilot2Error, match="film variant"):
        Autopilot2(db_session).check(submission(film_variant="with_hooks_only"))


def test_the_opening_music_plays_twice_as_long_and_goes_on_into_the_dark_gap(tmp_path):
    cfg = ai_config.opening_block_settings()
    track = [tmp_path / "m.wav"]
    _, timings = OM.assemble_command(tmp_path / "h.mp3", tmp_path / "c.mp3", track, 3.0, 12.0, tmp_path / "o.wav", cfg)
    heard = 12.0 + cfg.hook_pause_seconds
    assert cfg.music.length_factor == 2.0
    assert timings["music"] == [3.0, pytest.approx(3.0 + heard * 2)] and timings["total"] == pytest.approx(3.0 + heard * 2 + cfg.gap_seconds)
    assert timings["context"][1] == 3.0 + heard                                     # the voice and its pictures end where they did


def test_the_music_between_the_scenes_is_twice_as_long_as_before_and_the_outro_music_is_untouched():
    direction = ai_config.audio_direction
    before = {"music_bridge": (4.0, 6.0), "emotional_moment": (5.0, 6.0), "sting": (2.0, 4.0), "chapter_break": (5.0, 6.0)}
    assert {kind: tuple(direction.transitions[kind]) for kind in before} == {kind: (lo * 2, hi * 2) for kind, (lo, hi) in before.items()}
    assert direction.chapter_break_music_seconds == 12.0
    sting = next(c for c in ai_config.music_library.cues if c.id == "sting_reveal")
    assert sting.seconds == 8
    outro = json.load(open("config/parameters/outro.json"))["outro"]
    assert outro["music"]["prompt"].startswith("seamless loop, deep contemplative closing music")
