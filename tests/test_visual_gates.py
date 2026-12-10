"""The hard gates of the picture side: the person gate (no photo, clip or board card of a culprit before the film names them), the video gate (only videos provably about
the case, people in them tied to it) and the seen-items gate (only what the owner saw). Every gate is checked on the data type it guards and in the director and the script."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

from factories import make_blueprint, make_story_version

from app.db.models import Case, MvpCandidate, MvpRequirement, StoryPlan, VisualAsset, VisualPlan
from app.documentary.mvp import direct as DR
from app.documentary.mvp import visual_gate as VG
from app.documentary.visual_selection import gates as G
from app.documentary.visuals.spoilers import Firewall

ENTITIES = [{"key": "max_doe", "type": "person", "name": "Max Doe"}, {"key": "jane_roe", "type": "person", "name": "Jane Roe"},
            {"key": "mill_lane", "type": "place", "name": "Mill Lane"}, {"key": "town_hall", "type": "building", "name": "Town Hall"}]
SENTENCES = [{"start": 0.0, "display": "A woman was found."}, {"start": 100.0, "display": "Jane Roe was her name."}, {"start": 600.0, "display": "Police arrested Max Doe."}]


def make_case(db) -> Case:
    case = Case(canonical_title="Gate test", slug=uuid.uuid4().hex, language="en")
    db.add(case)
    db.commit()
    return case


def photo(db, case, code, title, subject="person", entities=None, provider="brave_images", asset_type="photo", spec=None, created=None, **kw) -> VisualAsset:
    asset = VisualAsset(case_id=case.id, asset_code=code, asset_type=asset_type, subject_type=subject, title=title, provider=provider, rights_status="editorial_review_required",
                        verification_status="verified", entities_json=json.dumps(entities or []), spec_json=json.dumps(spec or {}), local_path=f"x/{code}.jpg", **kw)
    if created:
        asset.created_at = created
    db.add(asset)
    db.commit()
    return asset


def story_plan(db, case, names):
    db.add(StoryPlan(case_id=case.id, version=1, language="en", target_minutes=30.0, status="approved", plan_json=json.dumps({"withheld_names": names})))
    db.commit()


# --- the person gate -----------------------------------------------------------------------------------------------------------------------------------------

def test_gated_persons_come_from_the_story_plan_victim_and_culprits(db_session):
    case = make_case(db_session)
    story_plan(db_session, case, [{"name": "Jane Roe", "role": "victim", "reveal_act": "act2"}, {"name": "Max Doe", "role": "culprit", "reveal_act": "act6"}])
    assert G.gated_persons(db_session, case, ENTITIES) == {"jane_roe": "victim", "max_doe": "culprit"}


def test_without_a_story_plan_the_people_the_facts_call_accused_are_gated(db_session):
    from app.db.models import Fact

    case = make_case(db_session)
    db_session.add(Fact(case_id=case.id, claim="Police arrested Max Doe on suspicion of murder.", category="arrest", confidence=0.9))
    db_session.commit()
    assert G.gated_persons(db_session, case, ENTITIES) == {"max_doe": "culprit"}


def test_photo_of_a_culprit_is_blocked_until_the_film_names_him(db_session):
    case = make_case(db_session)
    story_plan(db_session, case, [{"name": "Max Doe", "role": "culprit", "reveal_act": "act6"}])
    gate = G.PersonGate.for_film(db_session, case, SENTENCES, ENTITIES)
    assert gate.earned == {"max_doe": 600.0}
    mugshot = photo(db_session, case, "P1", "Max Doe, 44, pictured", entities=["Max Doe"])
    assert gate.reason_at(mugshot, 300.0) and gate.blocks_at(mugshot, 599.0)
    assert not gate.blocks_at(mugshot, 600.0)
    selfie = photo(db_session, case, "P2", "A selfie", spec={"picture_card": {"shows": "Max Doe takes a selfie", "people": [{"entity": "max_doe", "sure": "yes"}], "sha": None}})
    assert gate.blocks_at(selfie, 10.0)                                     # the card says who is in the picture, whatever the caption
    place = photo(db_session, case, "P3", "Mill Lane, home of Max Doe", subject="place")
    assert not gate.blocks_at(place, 10.0)                                  # a place picture is no face
    other = photo(db_session, case, "P4", "Jane Roe at home", entities=["Jane Roe"])
    assert not gate.blocks_at(other, 10.0)


def test_a_person_the_film_never_names_is_never_shown(db_session):
    case = make_case(db_session)
    story_plan(db_session, case, [{"name": "Max Doe", "role": "culprit", "reveal_act": "act6"}])
    gate = G.PersonGate.for_film(db_session, case, SENTENCES[:2], ENTITIES)
    assert gate.blocks_at(photo(db_session, case, "P5", "Max Doe", entities=["Max Doe"]), 99999.0)


def test_sweep_and_check_remove_early_photos_clips_and_name_board_cards(db_session):
    case = make_case(db_session)
    story_plan(db_session, case, [{"name": "Max Doe", "role": "culprit", "reveal_act": "act6"}])
    gate = G.PersonGate.for_film(db_session, case, SENTENCES, ENTITIES)
    mug = photo(db_session, case, "P1", "Max Doe pictured", entities=["Max Doe"])
    clip = photo(db_session, case, "V1", "Max Doe walks", subject="person", asset_type="video", entities=["Max Doe"])
    fine = photo(db_session, case, "P6", "Mill Lane", subject="place")
    assets = {a.asset_code: a for a in (mug, clip, fine)}
    shots = [{"kind": "image", "asset_id": "P1", "start": 100.0, "end": 120.0, "beat_id": "B1"}, {"kind": "video", "asset_id": "V1", "start": 120.0, "end": 130.0, "beat_id": "B1"},
             {"kind": "image", "asset_id": "P6", "start": 130.0, "end": 140.0, "beat_id": "B1"}, {"kind": "image", "asset_id": "P1", "start": 610.0, "end": 620.0, "beat_id": "B2"}]
    assert len(G.person_gate_problems(shots, assets, gate)) == 2
    removed = G.sweep_shots(shots, assets, gate)
    assert [r["asset"] for r in removed] == ["P1", "V1"] and shots[0]["kind"] == "black" and shots[1]["kind"] == "black" and shots[2]["asset_id"] == "P6" and shots[3]["asset_id"] == "P1"
    assert G.person_gate_problems(shots, assets, gate) == []
    board = [{"kind": "detective_board", "start": 200.0, "end": 220.0, "card": {"cards": [{"id": "c1", "title": "Max Doe is charged"}]}}]
    assert "names max_doe" in G.person_gate_problems(board, assets, gate)[0]
    assert G.person_gate_problems([{**board[0], "start": 700.0}], assets, gate) == []


def test_the_planners_shot_lists_lose_the_early_photo_and_keep_a_bare_stretch(db_session):
    case = make_case(db_session)
    story_plan(db_session, case, [{"name": "Max Doe", "role": "culprit", "reveal_act": "act6"}])
    gate = G.PersonGate.for_film(db_session, case, SENTENCES, ENTITIES)
    mug = photo(db_session, case, "P1", "Max Doe pictured", entities=["Max Doe"])
    beats = [{"beat_id": "B1", "shots": [{"command": "NEW_IMAGE", "share": 0.5, "asset_id": "P1"}, {"command": "NEW_IMAGE", "share": 0.5, "asset_id": "P1"}]}]
    removed = G.sweep_gaps(beats, {"B1": {"start": 500.0, "end": 700.0}}, {"P1": mug}, gate)
    assert [r["start"] for r in removed] == [500.0] and beats[0]["shots"][0]["gap"] is True and beats[0]["shots"][1]["asset_id"] == "P1"


def test_the_script_firewall_blocks_the_early_photo_in_every_fill(db_session):
    case = make_case(db_session)
    story_plan(db_session, case, [{"name": "Max Doe", "role": "culprit", "reveal_act": "act6"}])
    mug = photo(db_session, case, "P1", "Max Doe pictured", entities=["Max Doe"])
    guard = Firewall()
    guard.person_gate, guard.beat_starts = G.PersonGate.for_film(db_session, case, SENTENCES, ENTITIES), {"B1": 300.0, "B9": 650.0}
    assert guard.blocks("B1", mug) and not guard.blocks("B9", mug) and "before the film names them" in guard.why("B1", mug)


# --- the video gate ------------------------------------------------------------------------------------------------------------------------------------------

def source(db, case, code, title, **kw):
    return photo(db, case, code, title, subject="", asset_type="video_source", provider="youtube_clip", **kw)


def clip(db, case, code, title, parent, **kw):
    return photo(db, case, code, title, subject="", asset_type="video", provider="youtube_clip", spec={"parent": parent, **kw.pop("spec", {})}, **kw)


def test_a_video_is_allowed_only_when_its_source_names_the_case(db_session):
    case = make_case(db_session)
    source(db_session, case, "S1", "King Charles III Comes To Croydon!")
    unrelated = clip(db_session, case, "V1", "Officers escort a man to the police van", "S1")
    allowed, why = G.video_verdict(db_session, unrelated, ENTITIES)
    assert allowed is False and "not provably about the case" in why
    source(db_session, case, "S2", "Max Doe leaves court after the verdict")
    named = clip(db_session, case, "V2", "Officers escort a man to the police van", "S2")
    assert G.video_verdict(db_session, named, ENTITIES)[0] is True


def test_a_video_that_names_a_place_only_and_shows_people_needs_an_identity_check(db_session):
    case = make_case(db_session)
    source(db_session, case, "S3", "Police activity at Mill Lane")
    people = clip(db_session, case, "V3", "Officers lead a woman along the pavement", "S3")
    empty = clip(db_session, case, "V4", "A street with parked cars", "S3")
    assert G.video_verdict(db_session, people, ENTITIES)[0] is False and G.video_verdict(db_session, empty, ENTITIES)[0] is True
    checked = clip(db_session, case, "V5", "Officers lead a woman along the pavement", "S3", spec={"identity_verified": True})
    assert G.video_verdict(db_session, checked, ENTITIES)[0] is True


def test_the_owner_can_confirm_a_video_and_a_source_without_proof_is_refused(db_session):
    case = make_case(db_session)
    source(db_session, case, "S4", "Unrelated news", spec={"owner_confirmed_relevance": True})
    assert G.video_verdict(db_session, clip(db_session, case, "V6", "A crowd", "S4"), ENTITIES)[0] is True


def test_unrelated_videos_are_taken_back_from_every_verdict(db_session):
    case = make_case(db_session)
    story = make_story_version(db_session, case)
    bp = make_blueprint(db_session, case, story_version=story)
    plan = VisualPlan(case_id=case.id, blueprint_id=bp.id, version=1, status="requirements", requirements_json=json.dumps({"entities": ENTITIES, "beats": []}), validation_json="{}")
    db_session.add(plan)
    db_session.commit()
    source(db_session, case, "S1", "King Charles III Comes To Croydon!")
    bad = clip(db_session, case, "V1", "Officers escort a man", "S1")
    req = MvpRequirement(case_id=case.id, visual_plan_id=plan.id, requirement_key="B1.1", beat_id="B1", function="investigation", entity_key="mill_lane", spec_json="{}")
    db_session.add(req)
    db_session.flush()
    cand = MvpCandidate(requirement_id=req.id, visual_asset_id=bad.id, final_status="approved")
    db_session.add(cand)
    db_session.commit()
    refused = G.reject_unrelated_videos(db_session, case.id, ENTITIES)
    assert refused[0]["asset"] == "V1" and refused[0]["was"] == ["approved"] and "King Charles" in refused[0]["source_title"]
    db_session.refresh(cand)
    assert cand.final_status == "rejected" and G.reject_unrelated_videos(db_session, case.id, ENTITIES) == []


def test_verification_refuses_an_unrelated_video_without_asking_a_model(db_session):
    import asyncio

    from app.documentary.mvp import verify as VF

    case = make_case(db_session)
    bp = make_blueprint(db_session, case, story_version=make_story_version(db_session, case))
    plan = VisualPlan(case_id=case.id, blueprint_id=bp.id, version=1, status="requirements", requirements_json="{}", validation_json="{}")
    db_session.add(plan)
    db_session.commit()
    source(db_session, case, "S1", "King Charles III Comes To Croydon!")
    bad = clip(db_session, case, "V1", "Officers escort a man", "S1")
    req = MvpRequirement(case_id=case.id, visual_plan_id=plan.id, requirement_key="B1.1", beat_id="B1", function="investigation", entity_key="mill_lane", spec_json="{}")
    db_session.add(req)
    db_session.flush()
    cand = MvpCandidate(requirement_id=req.id, visual_asset_id=bad.id)
    db_session.add(cand)
    db_session.commit()

    async def never(*a, **k):
        raise AssertionError("no model is asked")

    asyncio.run(VF.verify_asset(db_session, case, bad, [(cand, req)], ENTITIES, [], never))
    db_session.refresh(cand)
    assert cand.final_status == "rejected"


# --- seen items ----------------------------------------------------------------------------------------------------------------------------------------------

def _plan_with_candidates(db, case, assets, approved_at=None, asset_ids=None):
    story = make_story_version(db, case)
    bp = make_blueprint(db, case, story_version=story)
    record = {"package_sha256": "x", "approved_at": (approved_at or datetime.now(UTC)).isoformat(), "note": None}
    if asset_ids is not None:
        record["asset_ids"] = asset_ids
    plan = VisualPlan(case_id=case.id, blueprint_id=bp.id, version=1, status="requirements", requirements_json=json.dumps({"entities": ENTITIES, "beats": []}),
                      validation_json=json.dumps({"mvp": {"owner_visual_approval": record}}))
    db.add(plan)
    db.commit()
    for n, asset in enumerate(assets):
        req = MvpRequirement(case_id=case.id, visual_plan_id=plan.id, requirement_key=f"B1.{n}", beat_id="B1", function="orientation", entity_key="mill_lane", spec_json="{}")
        db.add(req)
        db.flush()
        db.add(MvpCandidate(requirement_id=req.id, visual_asset_id=asset.id, final_status="approved", role="context"))
    db.commit()
    return plan, record


def test_items_added_after_the_approval_are_unseen_unless_the_app_made_them(db_session):
    case = make_case(db_session)
    seen = photo(db_session, case, "P1", "Mill Lane", subject="place")
    late = photo(db_session, case, "P2", "Mill Lane again", subject="place")
    app_made = photo(db_session, case, "G1", "Illustration", subject="place", provider="generated")
    plan, record = _plan_with_candidates(db_session, case, [seen, late, app_made], asset_ids=[seen.id])
    assert G.unseen_asset_ids(db_session, plan, record) == {late.id}
    assert G.unseen_asset_ids(db_session, plan, None) == set()


def test_an_approval_without_a_list_counts_what_existed_when_it_was_given(db_session):
    case = make_case(db_session)
    now = datetime.now(UTC)
    old = photo(db_session, case, "P1", "Mill Lane", subject="place", created=now - timedelta(hours=3))
    new = photo(db_session, case, "P2", "Mill Lane again", subject="place", created=now + timedelta(hours=1))
    plan, record = _plan_with_candidates(db_session, case, [old, new], approved_at=now)
    assert G.unseen_asset_ids(db_session, plan, record) == {new.id}


def test_the_director_leaves_out_unseen_items_and_unrelated_videos_and_the_status_reports_them(db_session):
    case = make_case(db_session)
    seen = photo(db_session, case, "P1", "Mill Lane", subject="place")
    late = photo(db_session, case, "P2", "Mill Lane again", subject="place")
    source(db_session, case, "S1", "King Charles III Comes To Croydon!")
    bad = clip(db_session, case, "V1", "Officers escort a man", "S1")
    source(db_session, case, "S2", "Max Doe at Mill Lane")
    good = clip(db_session, case, "V2", "A street", "S2")
    plan, _ = _plan_with_candidates(db_session, case, [seen, late, bad, good], asset_ids=[seen.id, bad.id, good.id])
    codes = {i.code for group in DR.approved_items(db_session, plan).values() for i in group}
    assert codes == {"P1", "V2"}
    state = VG.status(db_session, case.id)
    assert state["unseen_items"] == 1 and state["unseen_item_codes"] == ["P2"]


def test_the_approval_records_exactly_the_pictures_the_owner_saw(db_session):
    case = make_case(db_session)
    seen = photo(db_session, case, "P1", "Mill Lane", subject="place")
    plan, _ = _plan_with_candidates(db_session, case, [seen], asset_ids=[])
    validation = json.loads(plan.validation_json)
    validation["mvp"].pop("owner_visual_approval")
    plan.validation_json = json.dumps(validation)
    db_session.commit()
    VG.approve(db_session, case.id)
    db_session.refresh(plan)
    assert json.loads(plan.validation_json)["mvp"]["owner_visual_approval"]["asset_ids"] == [seen.id]


def test_a_shot_of_an_asset_that_was_never_approved_is_listed(db_session):
    case = make_case(db_session)
    ok = photo(db_session, case, "P1", "Mill Lane", subject="place")
    bad = photo(db_session, case, "V1", "A clip", subject="", asset_type="video", provider="youtube_clip")
    made = photo(db_session, case, "G1", "Map", subject="place", provider="generated")
    assets = {a.asset_code: a for a in (ok, bad, made)}
    shots = [{"kind": "image", "asset_id": c, "start": float(n)} for n, c in enumerate(("P1", "V1", "G1"))] + [{"kind": "map", "asset_id": "X", "start": 9.0}, {"kind": "black", "start": 10.0}]
    out = G.unapproved_shots(shots, assets, {"P1"})
    assert len(out) == 1 and out[0].startswith("V1 at 1.0s")


def test_compose_stops_a_film_that_names_a_culprit_early_and_sweeps_what_it_can():
    import inspect

    from app.documentary.production import script

    source_text = inspect.getsource(script.compose)
    assert "sweep_shots(final, assets, person_gate)" in source_text and "person_gate_problems(final, assets, person_gate)" in source_text
    assert "unapproved_shots" in inspect.getsource(script.build_production_script)


def test_the_victim_is_gated_by_the_config():
    from app.documentary.visual_selection.settings import settings

    assert {"victim", "culprit"} <= set(settings()["person_gate"]["gated_roles"])


def test_a_photo_or_clip_of_the_victim_may_not_open_the_film_before_she_is_named(db_session):
    case = make_case(db_session)
    story_plan(db_session, case, [{"name": "Jane Roe", "role": "victim", "reveal_act": "act2"}, {"name": "Max Doe", "role": "culprit", "reveal_act": "act6"}])
    gate = G.PersonGate.for_film(db_session, case, SENTENCES, ENTITIES)
    portrait = photo(db_session, case, "P1", "Jane Roe, 38", entities=["Jane Roe"])
    footage = photo(db_session, case, "V1", "Jane Roe walking", subject="person", asset_type="video", entities=["Jane Roe"])
    assets = {"P1": portrait, "V1": footage}
    opening = [{"kind": "image", "asset_id": "P1", "start": 5.0, "end": 20.0, "beat_id": "B1"}, {"kind": "video", "asset_id": "V1", "start": 20.0, "end": 30.0, "beat_id": "B1"},
               {"kind": "image", "asset_id": "P1", "start": 120.0, "end": 140.0, "beat_id": "B2"}]
    assert len(G.person_gate_problems(opening, assets, gate)) == 2             # the cold open and the context before act 2 may not show her
    G.sweep_shots(opening, assets, gate)
    assert [s["kind"] for s in opening] == ["black", "black", "image"]


# --- the owner's review lists everything that can be in a film -------------------------------------------------------------------------------------------------

def _reviewed_case(db):
    """A case whose needs plan has an approved photo, an approved clip of a case video, an approved clip of an unrelated video, a late photo and an app-made reconstruction."""
    case = make_case(db)
    story = make_story_version(db, case)
    bp = make_blueprint(db, case, story_version=story)
    bp.blueprint_json = json.dumps({"beats": [{"id": "B1", "summary": "Police search Mill Lane."}]})
    keep = photo(db, case, "P1", "Mill Lane at dusk", subject="place", source_name="news.example")
    source(db, case, "S1", "Max Doe at Mill Lane", source_url="https://video.example/watch?v=1", source_name="Example News")
    good = clip(db, case, "V1", "Officers at the lane", "S1")
    source(db, case, "S2", "King Charles III Comes To Croydon!", source_url="https://video.example/watch?v=2")
    bad = clip(db, case, "V2", "Officers escort a man", "S2")
    late = photo(db, case, "P2", "Mill Lane again", subject="place")
    made = photo(db, case, "G1", "Illustrative reconstruction: street", subject="place", provider="generated",
                 spec={"visual_selection": {"category": "C", "transparency_class": "ILLUSTRATIVE_RECONSTRUCTION", "label_key": "illustrative_reconstruction", "continuity_key": "vs:place:x"}})
    plan, _ = _plan_with_candidates(db, case, [keep, good, bad, late, made], asset_ids=[keep.id, good.id, bad.id])
    plan.requirements_json = json.dumps({"entities": ENTITIES, "beats": []})
    plan.blueprint_id = bp.id
    db.commit()
    return case, plan


def test_the_review_lists_every_video_clip_with_its_source_moment_rights_and_relevance(db_session):
    from app.documentary.mvp import film_items as FI

    case, _ = _reviewed_case(db_session)
    listed = FI.film_items(db_session, case.id)
    videos = {v["asset_code"]: v for v in listed["videos"]}
    assert set(videos) == {"V1", "V2"}
    good, bad = videos["V1"], videos["V2"]
    assert good["parent_code"] == "S1" and good["source_title"] == "Max Doe at Mill Lane" and good["source_url"] == "https://video.example/watch?v=1" and good["rights"] == "editorial_review_required"
    assert good["relevance"]["provably_about_the_case"] is True and good["film_state"] == "in the film's pool"
    assert good["moments"][0]["beat_id"] == "B1" and "Police search" in good["moments"][0]["beat"]
    assert bad["relevance"]["provably_about_the_case"] is False and bad["film_state"].startswith("refused") and listed["refused_videos"] == ["V2"]


def test_the_review_keeps_pictures_videos_and_app_made_reconstructions_in_separate_groups_and_marks_what_was_added(db_session):
    from app.documentary.mvp import film_items as FI

    case, _ = _reviewed_case(db_session)
    listed = FI.film_items(db_session, case.id)
    assert {p["asset_code"] for p in listed["photos"]} == {"P1", "P2"}
    assert [r["asset_code"] for r in listed["reconstructions"]] == ["G1"] and listed["reconstructions"][0]["reconstruction"]["label"] == "Illustrative Reconstruction"
    late = next(p for p in listed["photos"] if p["asset_code"] == "P2")
    assert late["unseen"] and "added since your approval" in late["film_state"] and listed["unseen"] == ["P2"]
    assert VG.status(db_session, case.id)["unseen_item_codes"] == ["P2"]


def test_every_shot_of_a_film_maps_to_an_item_the_review_shows(db_session):
    from app.db.models import ProductionScript
    from app.documentary.mvp import film_items as FI

    case, plan = _reviewed_case(db_session)
    shots = [{"kind": "image", "asset_id": "P1", "start": 1.0}, {"kind": "video", "asset_id": "V1", "start": 5.0}, {"kind": "image", "asset_id": "G1", "start": 9.0},
             {"kind": "map", "asset_id": "M1", "start": 12.0}, {"kind": "video", "asset_id": "V2", "start": 20.0}, {"kind": "image", "asset_id": "NOPE", "start": 30.0}]
    from app.db.models import EditorialBlueprint

    story_id = db_session.get(EditorialBlueprint, plan.blueprint_id).story_version_id
    db_session.add(ProductionScript(case_id=case.id, story_version_id=story_id, language="en", script_json=json.dumps({"shots": shots})))
    db_session.commit()
    result = FI.shot_map(db_session, case.id)
    assert result["shots"] == 5 and result["mapped"] == 4          # photo, clips (a refused one is shown, marked), reconstruction; the map is app-made
    assert [u["asset"] for u in result["unmapped"]] == ["NOPE"]


def test_the_film_items_api_serves_the_review(client, db_session):
    case, _ = _reviewed_case(db_session)
    body = client.get(f"/api/cases/{case.id}/mvp/film-items").json()
    assert set(body) >= {"photos", "videos", "reconstructions", "unseen"} and body["unseen"] == ["P2"]
    assert client.get(f"/api/cases/{case.id}/mvp/film-items/shots").json()["script_id"] is None
    state = client.get(f"/api/cases/{case.id}/mvp/visual-approval").json()
    assert state["unseen_items"] == 1 and state["unseen_item_codes"] == ["P2"]


def test_the_last_requirement_pass_never_puts_the_victim_on_screen_before_the_film_names_her(db_session):
    from app.documentary.mvp import satisfy as SA
    from app.documentary.visuals.usage import UsageTracker

    case = make_case(db_session)
    story_plan(db_session, case, [{"name": "Jane Roe", "role": "victim", "reveal_act": "act2"}])
    gate = G.PersonGate.for_film(db_session, case, SENTENCES, ENTITIES)             # she is named at 100 s
    portrait = photo(db_session, case, "WANT", "Jane Roe, 38, was found", entities=["Jane Roe"])
    filler = photo(db_session, case, "FILL", "Mill Lane", subject="place")
    assets = {a.asset_code: a for a in (portrait, filler)}
    required = {"B01": [{"key": "B01.1", "priority": "high", "approved": {"WANT"}}]}

    def run(start):
        shots = [{"beat_id": "B01", "kind": "image", "asset_id": "FILL", "start": start, "end": start + 20.0, "repeat": True}]
        tracker = UsageTracker({c: {"asset_id": c, "tier": 3} for c in assets})
        tracker.add("FILL", start, start + 20.0)
        placed = SA.ScriptRequirementPass(shots, required, assets, tracker, lambda beat, asset: False, lambda a: True,
                                          lambda a: {"asset_id": a.asset_code, "type": "photo"}, gate).run()
        return shots, placed

    shots, placed = run(40.0)
    assert [s["asset_id"] for s in shots] == ["FILL"] and placed == [], "before act 2 the requirement stays unmet instead of showing her"
    assert G.person_gate_problems(shots, assets, gate) == []
    shots, placed = run(120.0)
    assert [s["asset_id"] for s in shots] == ["WANT"] and placed[0]["asset"] == "WANT", "after her name she may be shown"


def test_the_production_script_checks_the_person_gate_again_after_the_requirement_pass():
    import inspect

    from app.documentary.production import script

    source_text = inspect.getsource(script.build_production_script)
    after_pass = source_text.split("satisfy_requirements(db, plan_row, script, assets, person_gate)", 1)[1]
    assert 'person_gate_problems(script["shots"], assets, person_gate)' in after_pass.split("speaker_overlays")[0]
