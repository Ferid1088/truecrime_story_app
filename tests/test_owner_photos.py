import asyncio
import json
from uuid import uuid4

from app.core.ai_config import ai_config
from app.db.models import Case, EditorialBlueprint, MvpCandidate, MvpRequirement, StoryVersion, VisualAsset, VisualPlan
from app.documentary.mvp import describe as DS
from app.documentary.mvp import owner_photos as OP
from app.documentary.mvp import verify as VF

ENTITIES = [{"key": "ent_caleb", "name": "Caleb Hart", "type": "person"}, {"key": "ent_jill", "name": "Jill Roe", "type": "person"}]


def _seed(db):
    case = Case(canonical_title="Owner photos", slug=f"op-{uuid4().hex[:8]}", language="en")
    db.add(case)
    db.commit()
    sv = StoryVersion(case_id=case.id, version=1, kind="final", language="en", story_text="t", narrative_angle="a")
    db.add(sv)
    db.commit()
    bp = EditorialBlueprint(case_id=case.id, story_version_id=sv.id, blueprint_json="{}")
    db.add(bp)
    db.commit()
    plan = VisualPlan(case_id=case.id, blueprint_id=bp.id, version=1, validation_json=json.dumps({"mvp": {"reveal_graph_id": 1}}))
    db.add(plan)
    db.commit()
    for i, key in enumerate(("caleb", "jill")):
        db.add(MvpRequirement(case_id=case.id, visual_plan_id=plan.id, requirement_key=f"B0{i}.1", beat_id=f"B0{i}",
                              function="evidence", entity_key=key, role_needed="evidence", priority="high", spec_json="{}"))
    asset = VisualAsset(case_id=case.id, asset_code=f"V{uuid4().hex[:6]}", asset_type="photo", local_path="x.jpg", sha256="abc",
                        rights_status="owned", found_during=OP.UPLOAD, title="IMG_1")
    db.add(asset)
    db.commit()
    return case, plan, asset


def _describer(shows_people):
    async def describe(db, case, asset, entities):
        spec = json.loads(asset.spec_json or "{}")
        spec["picture_card"] = {"shows": "two people", "people": [{"entity": k, "sure": "yes"} for k in shows_people],
                                "setting": "", "kind": "portrait", "sha": asset.sha256}
        asset.spec_json = json.dumps(spec)
        return True

    return describe


def test_an_owner_photo_waits_in_not_sure_for_the_persons_it_shows(db_session, monkeypatch):
    monkeypatch.setattr(DS, "describe_asset", _describer(["ent_caleb"]))
    case, plan, asset = _seed(db_session)
    out = asyncio.run(OP.attach(db_session, case, plan, ENTITIES))
    cands = db_session.query(MvpCandidate).filter_by(visual_asset_id=asset.id).all()
    assert out["offered_for"] == 1 and [c.final_status for c in cands] == ["needs_review"]
    assert VF.owner_settled(cands[0]) is None               # nothing is approved for the owner: he decides
    assert OP.people_shown(asset, ENTITIES) == ["Caleb Hart"]


def test_every_person_on_the_photo_gets_the_offer(db_session, monkeypatch):
    monkeypatch.setattr(DS, "describe_asset", _describer(["ent_caleb", "ent_jill"]))
    case, plan, asset = _seed(db_session)
    asyncio.run(OP.attach(db_session, case, plan, ENTITIES))
    assert db_session.query(MvpCandidate).filter_by(visual_asset_id=asset.id, final_status="needs_review").count() == 2
    assert OP.people_shown(asset, ENTITIES) == ["Caleb Hart", "Jill Roe"]


def test_a_verification_round_does_not_change_what_the_owner_approved_of_his_photo(db_session, monkeypatch):
    from app.documentary.mvp.api import apply_decision

    monkeypatch.setattr(DS, "describe_asset", _describer(["ent_caleb"]))
    case, plan, asset = _seed(db_session)
    asyncio.run(OP.attach(db_session, case, plan, ENTITIES))
    cand = db_session.query(MvpCandidate).filter_by(visual_asset_id=asset.id).one()
    apply_decision(db_session, cand, "approve", None)
    db_session.commit()
    cand.identity_status = "rejected"                     # a verifier would say so
    assert VF.final_status(cand) == "approved"
    asyncio.run(OP.attach(db_session, case, plan, ENTITIES))          # and the planner running again keeps it
    db_session.refresh(cand)
    assert cand.final_status == "approved"


def test_a_photo_the_owner_rejected_afterwards_is_not_approved_again(db_session, monkeypatch):
    from app.documentary.mvp.api import apply_decision

    monkeypatch.setattr(DS, "describe_asset", _describer(["ent_caleb"]))
    case, plan, asset = _seed(db_session)
    asyncio.run(OP.attach(db_session, case, plan, ENTITIES))
    cand = db_session.query(MvpCandidate).filter_by(visual_asset_id=asset.id).one()
    apply_decision(db_session, cand, "reject", None)
    db_session.commit()
    asyncio.run(OP.attach(db_session, case, plan, ENTITIES))
    db_session.refresh(cand)
    assert cand.final_status == "rejected"


def test_a_photo_without_a_matching_requirement_is_still_offered_in_not_sure(db_session, monkeypatch):
    monkeypatch.setattr(DS, "describe_asset", _describer([]))
    case, plan, asset = _seed(db_session)
    out = asyncio.run(OP.attach(db_session, case, plan, ENTITIES))
    cand = db_session.query(MvpCandidate).filter_by(visual_asset_id=asset.id).one()
    assert out["offered_for"] == 1 and out["without_requirement"] == [] and cand.final_status == "needs_review"


def test_a_photo_is_only_reported_when_the_plan_has_no_requirement_at_all(db_session, monkeypatch):
    monkeypatch.setattr(DS, "describe_asset", _describer([]))
    case, plan, asset = _seed(db_session)
    db_session.query(MvpRequirement).filter_by(visual_plan_id=plan.id).delete()
    db_session.commit()
    out = asyncio.run(OP.attach(db_session, case, plan, ENTITIES))
    assert out["without_requirement"] == [asset.asset_code] and out["offered_for"] == 0


def test_the_pieces_of_a_video_the_owner_added_are_offered_in_not_sure(db_session, monkeypatch):
    monkeypatch.setattr(DS, "describe_asset", _describer([]))
    case, plan, _ = _seed(db_session)
    piece = VisualAsset(case_id=case.id, asset_code="PCE1", asset_type="video", local_path="x.mp4", sha256="p1", rights_status="owned",
                        found_during=OP.VIDEO_UPLOAD, title="news clip", spec_json=json.dumps({"parent": "SRC1", "piece": 0, "window": [0, 4]}))
    db_session.add(piece)
    db_session.commit()
    out = asyncio.run(OP.attach(db_session, case, plan, ENTITIES))
    cand = db_session.query(MvpCandidate).filter_by(visual_asset_id=piece.id).one()
    assert cand.final_status == "needs_review" and out["offered_for"] >= 2         # the photo of the seed and the piece


def _png():
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (900, 700), (120, 90, 60)).save(buf, "PNG")
    return buf.getvalue()


def test_the_upload_offers_the_photo_and_names_the_people_it_shows(db_session, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from app.documentary.mvp import pipeline as PL
    from app.main import app

    monkeypatch.setattr(ai_config.documentary, "storage_dir", str(tmp_path))
    monkeypatch.setattr(DS, "describe_asset", _describer(["ent_caleb"]))
    monkeypatch.setattr(PL, "entities_with_dossiers", lambda db, case, requirements: ENTITIES)
    case, plan, _ = _seed(db_session)
    r = TestClient(app).post(f"/api/cases/{case.id}/visuals/upload", files={"file": ("a.png", _png(), "image/png")})
    assert r.status_code == 200
    assert r.json()["owner_photo"]["people"] == ["Caleb Hart"] and r.json()["owner_photo"]["offered_for"] == 1


def test_the_persons_the_owner_names_decide_where_the_photo_is_offered(db_session, monkeypatch):
    monkeypatch.setattr(DS, "describe_asset", _describer([]))          # the describer names nobody from a face
    case, plan, asset = _seed(db_session)
    OP.set_people(asset, ["jill"])
    out = asyncio.run(OP.attach(db_session, case, plan, ENTITIES))
    cand = db_session.query(MvpCandidate).filter_by(visual_asset_id=asset.id).one()
    assert out["offered_for"] == 1 and cand.final_status == "needs_review"
    assert db_session.get(MvpRequirement, cand.requirement_id).entity_key == "jill"
    assert OP.people_shown(asset, ENTITIES) == ["Jill Roe"]


def test_the_owner_can_name_the_persons_of_a_photo_afterwards(db_session, monkeypatch):
    from fastapi.testclient import TestClient

    from app.documentary.mvp import pipeline as PL
    from app.main import app

    monkeypatch.setattr(DS, "describe_asset", _describer([]))
    monkeypatch.setattr(PL, "entities_with_dossiers", lambda db, case, requirements: ENTITIES)
    case, plan, asset = _seed(db_session)
    client = TestClient(app)
    assert [p["key"] for p in client.get(f"/api/cases/{case.id}/mvp/persons").json()] == ["caleb", "jill"]
    r = client.put(f"/api/cases/{case.id}/mvp/assets/{asset.id}/people", json={"people": ["caleb"]})
    assert r.status_code == 200 and r.json()["people"] == ["Caleb Hart"] and r.json()["offered_for"] == 1
    assert client.put(f"/api/cases/{case.id}/mvp/assets/{asset.id}/people", json={"people": ["nobody"]}).status_code == 422


def test_the_review_shows_who_the_owner_said_is_on_a_photo(db_session, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.setattr(DS, "describe_asset", _describer([]))
    case, plan, asset = _seed(db_session)
    OP.set_people(asset, ["caleb", "jill"])
    asyncio.run(OP.attach(db_session, case, plan, ENTITIES))
    rows = TestClient(app).get(f"/api/cases/{case.id}/mvp/candidates?status=needs_review&group=true").json()
    assert {tuple(r["photo_people"]) for r in rows} == {("Caleb", "Jill")}
