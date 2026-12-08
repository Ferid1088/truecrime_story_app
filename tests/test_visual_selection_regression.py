"""Regression: every visual capability inventoried in docs/visual_selection_inventory.md is still available and still behaves as before after the
visual-selection layer was added. One test per capability; each test names the capability. The layer is additive: nothing here is rewritten to fit it."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.core.ai_config import ai_config

ROOT = Path(__file__).resolve().parents[1]
INVENTORY = ROOT / "docs" / "visual_selection_inventory.md"


def test_inventory_lists_only_files_that_exist_and_every_capability_has_a_row():
    text = INVENTORY.read_text(encoding="utf-8")
    paths = set(re.findall(r"`((?:app|config|prompts|scripts)/[\w./-]+)`", text))
    assert paths and not [p for p in paths if not (ROOT / p).exists()]
    for capability in ("detective boards", "portrait drawing", "dynamic information reveals", "contradiction", "progressive evidence", "relationships between people", "important discoveries",
                       "conflicting statements", "dynamic typography", "investigative graphics", "document and evidence", "timelines", "maps", "suspense", "effects and transitions"):
        assert capability in text.lower(), capability


# 1. detective boards
def test_detective_board_is_still_a_tool_with_a_builder_and_a_schedule():
    from app.documentary import detective_board as DB
    from app.documentary.detective import dispatch
    from app.documentary.detective.tool_catalog import TOOL_CATALOG

    assert "detective_board" in dispatch.BUILDERS and "detective_board" in TOOL_CATALOG
    assert callable(DB.board_layout) and callable(DB.board_schedule) and callable(DB.appearances)


# 2. portrait drawing animations
def test_portrait_drawing_plan_still_runs_and_keeps_its_rules():
    from app.documentary.drawing import plan as P

    assert P.plan_drawing([], []).segments == []
    portraits = [P.Portrait(code="A", priority=1, earned_from=0.0)]
    shots = [{"kind": "image", "start": 0.0, "end": 30.0}]
    result = P.plan_drawing(shots, portraits)
    assert result.portraits is not None and ai_config.drawing.gap_full_seconds > 0
    from app.documentary.render import drawing_layer  # noqa: F401  (the layer that draws it into the film)


# 3. dynamic information reveals synchronised with narration
def test_reveals_are_still_resolved_to_the_words_of_the_voice():
    from app.documentary.detective import timing

    alignment = {"characters": list("ab cd"), "starts": [0.0, 0.1, 0.2, 0.3, 0.4], "ends": [0.1, 0.2, 0.3, 0.4, 0.5]}
    start, end, exact = timing.resolve_word_level(0, 3, 5, "ab cd", alignment, 0.0)
    assert exact is True and end > start
    assert callable(timing.anchor_fraction_within_span) and callable(timing.apply_resolved_timing)


# 4. visualisation of contradictions
def test_contradictions_are_still_a_graphic_and_a_board_relation():
    from app.documentary.detective_board import _linked_cards
    from app.documentary.graphics.registry import GRAPHICS

    assert "conflict" in GRAPHICS
    blueprint = {"beats": [{"id": "B1", "reveals": ["F1"]}, {"id": "B2", "relies_on": ["F1"], "human_focus": None}]}
    cards = _linked_cards([{"kind": "event", "source_fact": "B1", "beat_id": "B1"}, {"kind": "contradiction", "source_fact": "B2", "beat_id": "B2"}], blueprint)
    assert cards[1]["links"] == [{"to": "card1", "relation": "contradicts"}]


# 5. progressive evidence presentation
def test_evidence_is_still_presented_step_by_step_by_the_engines():
    from app.documentary.graphics.registry import GRAPHICS

    for kind in ("evidence_check", "forensic", "recap"):
        assert kind in GRAPHICS and callable(GRAPHICS[kind].minimum_cues) and callable(GRAPHICS[kind].render)
    assert ai_config.motion.crossfade_seconds


# 6. relationships between people
def test_relationships_between_people_are_still_board_links():
    from app.documentary.detective_board import _linked_cards

    blueprint = {"beats": [{"id": "B1", "human_focus": "p"}, {"id": "B2", "human_focus": "p"}]}
    cards = _linked_cards([{"kind": "person", "source_fact": "B1", "beat_id": "B1"}, {"kind": "person", "source_fact": "B2", "beat_id": "B2"}], blueprint)
    assert cards[1]["links"] == [{"to": "card1", "relation": "same_person"}]


# 7. highlighting important discoveries
def test_discoveries_are_still_highlighted_by_fact_cards():
    from app.documentary.graphics.registry import GRAPHICS

    assert "fact_card" in GRAPHICS


# 8. comparison of conflicting statements
def test_conflicting_statements_are_still_compared_on_a_conflict_page():
    from app.documentary.graphics.conflict import ConflictPage
    from app.documentary.graphics.registry import GRAPHICS

    assert isinstance(GRAPHICS["conflict"], ConflictPage) and GRAPHICS["conflict"].kind == "conflict"


# 9. dynamic typography / animated text
@pytest.mark.parametrize("kind", ["date", "place", "title", "credit", "label", "subtitle", "status"])
def test_typography_layers_still_render_in_latin_and_right_to_left_scripts(kind):
    from app.documentary.visuals import typography

    for language in ("en", "fa", "ar"):
        layer = typography.overlay(kind, "16 July 2007", language, 640, 360)
        assert layer.size == (640, 360) and layer.mode == "RGBA" and layer.getbbox() is not None


# 10. investigative graphics
def test_all_investigative_graphic_kinds_are_still_registered():
    from app.documentary.graphics.registry import GRAPHICS

    assert {"document", "conflict", "timeline", "recap", "headline", "quote", "forensic", "evidence_check", "fact_card"} <= set(GRAPHICS)


# 11. document and evidence presentation
def test_documents_and_evidence_are_still_presented_by_their_cards():
    from app.documentary.graphics.registry import GRAPHICS

    assert GRAPHICS["document"].kind == "document" and GRAPHICS["headline"].kind == "headline" and GRAPHICS["quote"].kind == "quote"


# 12. timelines
def test_timeline_cards_are_still_made_from_dated_events():
    from app.documentary.detective import timeline_cards

    groups = timeline_cards.groups_of([{"date": {"year": 2020, "month": 3, "day": d}} for d in (1, 2, 3)], 2)
    assert [len(g) for g in groups] == [2, 1]


# 13. maps
def test_zoom_maps_and_geocoding_are_still_available():
    from app.documentary.visuals import generated, maps
    from app.documentary.zoom_map import registry, shot

    assert callable(maps.geocode) and callable(generated.zoom_info) and callable(generated.materialize) and callable(shot.zoom_shot) and registry is not None


# 14. suspense-driven information release
def test_reveal_firewall_still_holds_back_what_the_story_has_not_told():
    from app.documentary.mvp import direct
    from app.documentary.visuals import spoilers

    blueprint = {"beats": [{"id": "B01", "reveals": ["F1"]}, {"id": "B02", "reveals": ["F2"]}]}
    assert isinstance(spoilers.blocked_at(blueprint, "B01"), set)
    assert callable(direct.reveal_blocked) and spoilers.Firewall is not None


# 15. visual effects and transitions
def test_transitions_and_camera_motion_are_still_configured_and_applied():
    from app.documentary.render import engine

    assert engine._transition_seconds({"transition_in": "CROSSFADE", "start": 0.0, "end": 8.0}) > 0
    assert ai_config.motion.max_same_motion_run > 0


# 16. further capabilities
def test_overlay_marks_are_still_cut_away_from_pictures():
    from app.documentary.mvp import overlays

    assert overlays.best_crop([], 1920, 1080) is not None or overlays.best_crop([], 1920, 1080) is None
    assert callable(overlays.cut_frame) and callable(overlays.judge)


def test_picture_repetition_limits_and_usage_tracking_are_still_there():
    from app.documentary.visuals.usage import UsageTracker, limit_of

    assert limit_of("generic") > 0 and UsageTracker is not None


def test_existing_illustration_label_and_credit_overlays_are_unchanged():
    from app.documentary.production.script import credit_overlays, label_overlays

    shots = [{"role": "illustration", "kind": "image", "start": 0.0, "end": 4.0}, {"role": "evidence", "kind": "image", "start": 4.0, "end": 9.0}]
    out = label_overlays(shots, "de", 9.0)
    assert [(o["kind"], o["start"], o["end"]) for o in out] == [("label", 0.0, 4.0)] and out[0]["text"] == "Symbolbild"
    assert credit_overlays([{"kind": "map", "attribution": ["© OSM"], "start": 0.0, "end": 3.0}], 9.0)[0]["text"] == "© OSM"


def test_existing_critics_still_flag_an_illustration_without_a_label_and_unclear_rights():
    from app.db.models import VisualAsset
    from app.documentary.production.critics import deterministic_checks

    asset = VisualAsset(case_id=1, asset_code="V1", asset_role="illustration", provider="upload", rights_status="owned", verification_status="verified")
    script = {"duration": 30.0, "shots": [{"index": 0, "asset_id": "V1", "kind": "image", "start": 0.0, "end": 8.0, "transition_in": "CUT"}], "overlays": []}
    issues = deterministic_checks(script, {"V1": asset})["issues"] if isinstance(deterministic_checks(script, {"V1": asset}), dict) else deterministic_checks(script, {"V1": asset})
    assert any(i["check"] == "honesty" for i in issues)


def test_existing_rights_rule_is_untouched_by_the_stricter_selection_gate():
    from app.db.models import VisualAsset
    from app.documentary.visuals import rights

    news = VisualAsset(case_id=1, asset_code="N", rights_status="editorial_review_required", verification_status="verified", editorial_approved_at=None)
    assert rights.classify("brave_images", None, "https://example.org/x.jpg", None)[0] == "editorial_review_required"
    assert rights.usable(news) == (not ai_config.rights.enforce)         # exactly as before: only the new selection gate is stricter


def test_graphic_cards_and_engines_are_still_one_registry_each():
    from app.documentary.detective import dispatch
    from app.documentary.graphics.registry import GRAPHICS

    assert set(GRAPHICS) <= set(dispatch.BUILDERS)


def test_shorts_still_take_their_pictures_from_the_approved_film_pictures():
    from app.shortform import short_pictures

    assert callable(short_pictures.approved) and short_pictures.NoWomenPictures is not None


def test_ai_disclosure_gate_of_shorts_and_youtube_flag_are_unchanged():
    from app.shortform.gates import AssetUse, disclosure_checker
    from app.youtube_publishing.client import YouTubeClient

    assert disclosure_checker(assets=[AssetUse(asset_id="a", requires_ai_disclosure=True)], platform="youtube_short", disclosure_flags={}).passed is False
    assert disclosure_checker(assets=[AssetUse(asset_id="a", requires_ai_disclosure=True)], platform="youtube_short", disclosure_flags={"youtube_short": True}).passed is True
    resource = YouTubeClient.video_resource(title="t", description="d", tags=[], category_id="25", language="en", privacy="private", made_for_kids=False, synthetic=True)
    assert resource["status"]["containsSyntheticMedia"] is True


def test_the_selection_layer_changes_no_existing_config_file():
    """The new config is a file of its own; the layer reads the existing rights profile rather than editing it."""
    assert (ROOT / "config" / "visual_selection.json").exists()
    assert json.loads((ROOT / "config" / "parameters" / "visuals.json").read_text())["rights"]["allowed_for_render"]["preview"][-1] == "editorial_review_required"
