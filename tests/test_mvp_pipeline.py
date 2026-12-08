import asyncio
import json
from uuid import uuid4

from app.core.concurrency import slot
from app.providers.generation.base import GenerationResult
from app.db.models import (Case, EditorialBlueprint, MvpCandidate, MvpRequirement, StoryVersion,
                           VisualAsset, VisualPlan)
from app.documentary.mvp import pipeline as P
from app.documentary.mvp import verify as V


def test_verification_does_not_deadlock_when_candidates_outnumber_the_vision_slots(db_session, monkeypatch):
    """The provider takes a vision slot for every picture call; the stage must not hold one as well."""
    from app.core import concurrency

    monkeypatch.setattr(concurrency.ai_config.concurrency, "vision", 2)
    case = Case(canonical_title="Deadlock proof", slug=f"dl-{uuid4().hex[:8]}", language="en")
    db_session.add(case)
    db_session.commit()
    sv = StoryVersion(case_id=case.id, version=1, kind="final", language="en", story_text="t",
                      narrative_angle="a")
    db_session.add(sv)
    db_session.commit()
    bp = EditorialBlueprint(case_id=case.id, story_version_id=sv.id, blueprint_json="{}")
    db_session.add(bp)
    db_session.commit()
    plan = VisualPlan(case_id=case.id, blueprint_id=bp.id, version=1)
    db_session.add(plan)
    db_session.commit()
    req = MvpRequirement(case_id=case.id, visual_plan_id=plan.id, requirement_key="B01.1", beat_id="B01",
                         function="evidence", entity_key="e", role_needed="evidence", priority="high",
                         spec_json="{}")
    db_session.add(req)
    db_session.commit()
    for i in range(8):
        a = VisualAsset(case_id=case.id, asset_code=f"V{i}", local_path="x.jpg", rights_status="public_domain")
        db_session.add(a)
        db_session.commit()
        db_session.add(MvpCandidate(requirement_id=req.id, visual_asset_id=a.id))
    db_session.commit()

    async def provider_like_judge(case_, asset, entities, facts, agent, db=None):
        async with slot("vision"):          # what the real provider does around every call
            await asyncio.sleep(0.01)
        return V.Verdict(False, {"error": "scripted"})

    monkeypatch.setattr(V, "model_judge", provider_like_judge)
    monkeypatch.setattr(P.ND, "build_pack", lambda db, case_id: ({"facts": []}, []))
    monkeypatch.setattr(P, "entities_with_dossiers", lambda db, case_, reqs: [])
    out = asyncio.run(asyncio.wait_for(
        P.verify_pending(db_session, case, plan, {"entities": [], "beats": []}), 20))
    assert out["judged"] == 8 and json.dumps(out["by_status"])


def test_a_calls_timeout_never_includes_waiting_for_a_vision_slot(db_session, monkeypatch):
    from app.core import concurrency
    from app.documentary.mvp import verify as verify_module

    monkeypatch.setattr(concurrency.ai_config.concurrency, "vision", 2)
    monkeypatch.setattr(verify_module.ai_config.mvp(), "call_timeout_s", 0.35)
    monkeypatch.setattr(verify_module.ai_config.mvp().verification, "transient_failure_retries", 0)
    case = Case(canonical_title="Queue proof", slug=f"q-{uuid4().hex[:8]}", language="en")
    db_session.add(case)
    db_session.commit()
    sv = StoryVersion(case_id=case.id, version=1, kind="final", language="en", story_text="t",
                      narrative_angle="a")
    db_session.add(sv)
    db_session.commit()
    bp = EditorialBlueprint(case_id=case.id, story_version_id=sv.id, blueprint_json="{}")
    db_session.add(bp)
    db_session.commit()
    plan = VisualPlan(case_id=case.id, blueprint_id=bp.id, version=1)
    db_session.add(plan)
    db_session.commit()
    req = MvpRequirement(case_id=case.id, visual_plan_id=plan.id, requirement_key="B01.1", beat_id="B01",
                         function="evidence", entity_key="e", role_needed="evidence", priority="high",
                         spec_json="{}")
    db_session.add(req)
    db_session.commit()
    for i in range(12):
        a = VisualAsset(case_id=case.id, asset_code=f"Q{i}", local_path="x.jpg", rights_status="public_domain")
        db_session.add(a)
        db_session.commit()
        db_session.add(MvpCandidate(requirement_id=req.id, visual_asset_id=a.id))
    db_session.commit()

    async def slow_agent(name, gen, body, **kw):
        async with slot("vision"):          # the provider's own slot; each call takes 0.15 s
            await asyncio.sleep(0.15)
        return {"matches": [{"entity": "e", "relation": "unrelated"}], "confidence": 0.9}, \
            GenerationResult(text="{}", model="m", provider="fake")

    monkeypatch.setattr(V, "run_agent", slow_agent)
    monkeypatch.setattr(V, "get_generation_provider", lambda: object())
    monkeypatch.setattr(V.IM, "data_url", lambda p: "data:image/jpeg;base64,AA==")
    async def no_image(asset):
        return None

    monkeypatch.setattr(V, "checked_image", no_image)
    monkeypatch.setattr(P.ND, "build_pack", lambda db, case_id: ({"facts": []}, []))
    monkeypatch.setattr(P, "entities_with_dossiers", lambda db, case_, reqs: [{"key": "e", "name": "E", "type": "person"}])
    out = asyncio.run(P.verify_pending(db_session, case, plan, {"entities": [], "beats": []}))
    assert out["by_status"]["transient_failure"] == 0 and out["by_status"]["rejected"] == 12


class _Seg:
    id = 1


def _host_env(db_session, monkeypatch, *, ready_after):
    """A film with two planned host scenes; `ready_after` says how many get a verified avatar once run."""
    from types import SimpleNamespace

    from app.documentary import host as host_module
    from app.documentary import host_scenes
    from app.documentary.production import host_timeline as HT

    case = Case(canonical_title="Host proof", slug=f"hp-{uuid4().hex[:8]}", language="en")
    db_session.add(case)
    db_session.commit()
    scenes = [SimpleNamespace(id=1, voice_path=None), SimpleNamespace(id=2, voice_path=None)]
    state = {"ready": [], "run": []}

    class FakeQuery:
        def filter(self, *a):
            return self

        def order_by(self, *a):
            return self

        def all(self):
            return scenes

    monkeypatch.setattr(db_session, "query", lambda *a, **k: FakeQuery())
    monkeypatch.setattr(host_module, "latest_host_segments", lambda db, vid: _Seg())
    monkeypatch.setattr(host_module, "HostDirector", lambda: SimpleNamespace(retime_scene=None))
    monkeypatch.setattr("app.agents.stage_director.StageDirector", lambda: SimpleNamespace(direct=None))

    async def run_scene(db, scene, until, retimer=None, director=None):
        state["run"].append((scene.id, until))
        if until == "avatar" and len(state["run"]) <= ready_after:
            state["ready"].append({"scene_id": scene.id, "position": "mid", "beat_id": "B02", "seconds": 20.0})

    monkeypatch.setattr(host_scenes, "run_scene", run_scene)
    monkeypatch.setattr(HT, "host_items", lambda db, version: list(state["ready"]))
    monkeypatch.setattr(P.ai_config.host, "required_for_film", True)
    monkeypatch.setattr(P.ai_config.host, "enabled", True)
    monkeypatch.setattr(P.ai_config.avatar, "enabled", True)
    return case, state


def test_the_host_stage_produces_every_planned_scene_before_the_film_is_directed(db_session, monkeypatch):
    case, state = _host_env(db_session, monkeypatch, ready_after=2)
    out = asyncio.run(P.stage_host(db_session, case, type("V", (), {"id": 1})(), "en"))
    assert state["run"] == [(1, "avatar"), (2, "avatar")] and out["scenes"] == 2 and out["host_seconds"] == 40.0


def test_the_host_stage_fails_the_film_when_a_scene_cannot_be_produced(db_session, monkeypatch):
    import pytest

    case, state = _host_env(db_session, monkeypatch, ready_after=1)
    with pytest.raises(RuntimeError, match="no verified avatar"):
        asyncio.run(P.stage_host(db_session, case, type("V", (), {"id": 1})(), "en"))


def test_the_host_stage_is_skipped_only_when_the_host_cannot_appear(db_session, monkeypatch):
    case, state = _host_env(db_session, monkeypatch, ready_after=2)
    monkeypatch.setattr(P.ai_config.avatar, "enabled", False)
    assert asyncio.run(P.stage_host(db_session, case, type("V", (), {"id": 1})(), "en"))["skipped"] is True


def test_a_film_without_the_host_avatar_or_with_missing_music_is_not_review_ready(db_session, monkeypatch):
    monkeypatch.setattr(P.ai_config.host, "required_for_film", True)
    monkeypatch.setattr(P.ai_config.host, "enabled", True)
    monkeypatch.setattr(P.ai_config.avatar, "enabled", True)
    case = Case(canonical_title="Gate proof", slug=f"gp-{uuid4().hex[:8]}", language="en")
    db_session.add(case)
    db_session.commit()
    sv = StoryVersion(case_id=case.id, version=1, kind="final", language="en", story_text="t",
                      narrative_angle="a")
    db_session.add(sv)
    db_session.commit()
    bp = EditorialBlueprint(case_id=case.id, story_version_id=sv.id, blueprint_json="{}")
    db_session.add(bp)
    db_session.commit()
    plan = VisualPlan(case_id=case.id, blueprint_id=bp.id, version=1)
    db_session.add(plan)
    db_session.commit()
    manifest = {"timeline": {"sentences": []}, "mix": {"placements": [{}, {}, {}]}}
    script = {"duration": 10.0, "shots": [], "avatar_used": False, "music": [{}]}
    report = P.stage_coverage(db_session, plan, script, manifest)
    text = " ".join(report["blocking"])
    assert "no host avatar" in text and "3 music placement(s) planned, 1 in the film" in text
    assert report["host"]["required"] is True and report["music"] == {"planned": 3, "in_film": 1}


def test_the_marks_are_cut_away_before_the_pictures_are_labelled_for_their_place_in_the_story(monkeypatch):
    import asyncio
    import json
    from types import SimpleNamespace

    from app.documentary.mvp import direct as DR
    from app.documentary.mvp import evidence as EV
    from app.documentary.mvp import pipeline as PL

    calls = []

    async def scan(db, case, plan):
        calls.append("overlays")
        return {}

    async def label(db, case, plan, bp):
        calls.append("timing")
        return {}

    async def direct_film(*args, **kw):
        calls.append("direct")
        return {"gaps": []}

    monkeypatch.setattr("app.documentary.detective.timeline.timeline_for", lambda *a, **k: None)

    async def nothing(*args, **kw):
        return {}

    target = SimpleNamespace(plan_json="{}", validation_json="{}")
    monkeypatch.setattr(PL.REF, "is_reference_film", lambda db, plan: False)     # an English film (the plan here is a stand-in)
    monkeypatch.setattr(PL, "scan_overlays", scan)
    monkeypatch.setattr(PL, "label_timing", label)
    async def describe(db, case, assets, entities):
        calls.append("describe")
        return {}

    async def inspect(*args, **kw):
        calls.append("people")
        return SimpleNamespace(rows=[], without=[])

    monkeypatch.setattr(PL.PE, "inspect", inspect)
    monkeypatch.setattr(PL.DR, "beat_windows", lambda manifest: [])
    monkeypatch.setattr(PL.DR, "approved_items", lambda db, plan: {})
    monkeypatch.setattr(PL.DS, "describe_approved", describe)
    monkeypatch.setattr(PL.DS, "approved_assets", lambda db, plan: [])
    monkeypatch.setattr(PL.DS, "portrait_assets", lambda db, case_id, plan: [])
    monkeypatch.setattr(PL, "entities_with_dossiers", lambda db, case, requirements: [])
    monkeypatch.setattr(PL, "language_plan", lambda *a: target)
    monkeypatch.setattr(PL, "requirements_of", lambda plan: [])
    monkeypatch.setattr(PL, "case_region", lambda case: None)
    monkeypatch.setattr(PL.RV, "supersede", lambda *a: None)
    monkeypatch.setattr(DR, "direct_film", direct_film)
    monkeypatch.setattr(PL, "place_must_use", lambda *a: {})
    monkeypatch.setattr(EV, "localize_graphics", nothing)
    monkeypatch.setattr("app.documentary.visuals.generated.materialize", nothing)
    needs = SimpleNamespace(validation_json=json.dumps({"mvp": {"reveal_graph_id": 1}}))
    bp = SimpleNamespace(blueprint_json="{}")
    asyncio.run(PL.stage_direct(SimpleNamespace(commit=lambda: None), SimpleNamespace(id=1), needs, bp, {"timeline": {}}, "en"))
    assert calls == ["overlays", "timing", "describe", "people", "direct"], \
        "only the approved pictures are described, after they are cut and labelled; the people are checked before the plan is made"


def _review_inputs(tmp_path):
    film = tmp_path / "film.mp4"
    film.write_bytes(b"film")
    probe = {"black_seconds": 0, "frozen_stretches": [], "audio_codec": "aac"}
    return film, {"blocking": []}, probe


def _script(db, case, language):
    """The production script a review points to: a real row (PostgreSQL enforces the foreign key)."""
    from factories import make_story_version

    from app.db.models import ProductionScript

    version = make_story_version(db, case, kind="final", language=language)
    row = ProductionScript(case_id=case.id, story_version_id=version.id, language=language)
    db.add(row)
    db.commit()
    return row.id


def test_a_film_that_passed_the_checks_is_approved_at_once_unless_its_language_is_reviewed_by_the_owner(db_session, tmp_path, monkeypatch):
    from app.core.ai_config import ai_config

    assert ai_config.mvp().review.owner_review_languages == []           # no language is reviewed by the owner any more (Persian was the only one)
    monkeypatch.setattr(ai_config.mvp().review, "owner_review_languages", ["fr"])
    case = Case(canonical_title="Review gate", slug=f"rg-{uuid4().hex[:8]}", language="en")
    db_session.add(case)
    db_session.commit()
    film, coverage, probe = _review_inputs(tmp_path)

    german = P.stage_review(db_session, case, "de", _script(db_session, case, "de"), film, coverage, probe)
    reviewed = P.stage_review(db_session, case, "fr", _script(db_session, case, "fr"), film, coverage, probe)

    assert german["state"] == "APPROVED"
    assert reviewed["state"] == "AWAITING_OWNER_REVIEW"


def test_the_dark_gap_of_the_opening_block_is_not_counted_as_black_frames_of_the_file(db_session, tmp_path):
    case = Case(canonical_title="Review gap", slug=f"rp-{uuid4().hex[:8]}", language="en")
    db_session.add(case)
    db_session.commit()
    film, _, probe = _review_inputs(tmp_path)
    probe["black_seconds"] = 2.1
    meant = P.stage_review(db_session, case, "de", _script(db_session, case, "de"), film, {"blocking": [], "opening_gap_seconds": 2.0}, probe)
    other = P.stage_review(db_session, case, "fr", _script(db_session, case, "fr"), film, {"blocking": []}, probe)
    assert meant["state"] == "APPROVED" and other["state"] == "PRODUCING"


def test_a_film_the_checks_held_back_is_not_approved_whatever_its_language(db_session, tmp_path):
    case = Case(canonical_title="Review gate held", slug=f"rh-{uuid4().hex[:8]}", language="en")
    db_session.add(case)
    db_session.commit()
    film, _, probe = _review_inputs(tmp_path)

    held = P.stage_review(db_session, case, "de", _script(db_session, case, "de"), film, {"blocking": ["a gap in the pictures"]}, probe)

    assert held["state"] == "PRODUCING" and held["review_ready"] is False


def test_the_host_stage_can_stop_at_the_voices_and_makes_the_videos_in_a_later_run(db_session, monkeypatch):
    case, state = _host_env(db_session, monkeypatch, ready_after=2)
    version = type("V", (), {"id": 1})()

    voices = asyncio.run(P.stage_host(db_session, case, version, "fa", until="voice"))

    assert state["run"] == [(1, "voice"), (2, "voice")] and voices == {"voice_only": True, "scenes": 2, "already_voiced": 0, "voiced_now": 2}
    assert state["ready"] == [], "no avatar video exists before the later run"

    state["run"].clear()
    videos = asyncio.run(P.stage_host(db_session, case, version, "fa"))
    assert state["run"] == [(1, "avatar"), (2, "avatar")] and videos["scenes"] == 2


def test_no_language_waits_for_the_approval_of_its_voices_before_its_avatar_videos():
    from app.core.ai_config import ai_config

    assert ai_config.host.avatar_after_voice_approval_languages == []
