import json
from uuid import uuid4

from app.db.models import Case, MvpCandidate, MvpRequirement, VisualAsset, VisualPlan
from app.documentary.mvp import owner_photos as OP
from app.documentary.mvp import uploads as UP
from app.documentary.visuals import pieces as PC


def _case(db):
    case = Case(canonical_title="Uploads", slug=f"up-{uuid4().hex[:8]}", language="en")
    db.add(case)
    db.commit()
    return case


def _asset(db, case, **kw):
    a = VisualAsset(case_id=case.id, asset_code=f"V{uuid4().hex[:6]}", local_path="x", sha256=uuid4().hex, rights_status="owned", **kw)
    db.add(a)
    db.commit()
    return a


def test_an_upload_is_listed_at_once_even_when_the_planner_has_matched_nothing(db_session):
    case = _case(db_session)
    photo = _asset(db_session, case, asset_type="photo", found_during=OP.UPLOAD, title="IMG_1")
    other = _asset(db_session, _case(db_session), asset_type="photo", found_during=OP.UPLOAD)        # another case's photo is not listed
    found = UP.uploads_of(db_session, case.id)
    assert [i["id"] for i in found] == [photo.id] and other.id not in [i["id"] for i in found]
    assert found[0]["kind"] == "photo" and "offered in Not sure the moment it has" in found[0]["state"]
    assert found[0]["thumbnail_url"] == f"/api/visuals/{photo.id}/file?thumb=1"


def test_a_photo_the_owner_approved_says_for_how_many_needs(db_session):
    case = _case(db_session)
    photo = _asset(db_session, case, asset_type="photo", found_during=OP.UPLOAD)
    plan = VisualPlan(case_id=case.id, blueprint_id=1, version=1)
    db_session.add(plan)
    db_session.commit()
    req = MvpRequirement(case_id=case.id, visual_plan_id=plan.id, requirement_key="B01.1", beat_id="B01", function="evidence",
                         entity_key="x", role_needed="evidence", priority="high", spec_json="{}")
    db_session.add(req)
    db_session.commit()
    db_session.add(MvpCandidate(requirement_id=req.id, visual_asset_id=photo.id, final_status="approved"))
    db_session.commit()
    assert UP.uploads_of(db_session, case.id)[0]["state"] == "you approved it for 1 picture need"


def test_an_uploaded_video_is_listed_once_with_its_pieces_and_a_cut_that_failed_says_why(db_session):
    case = _case(db_session)
    source = _asset(db_session, case, asset_type=PC.SOURCE_TYPE, found_during=UP.VIDEO_UPLOAD, title="news")
    for k in range(2):
        _asset(db_session, case, asset_type="video", found_during=UP.VIDEO_UPLOAD,
               spec_json=json.dumps({"parent": source.asset_code, "piece": k, "window": [0, 3]}))
    found = UP.uploads_of(db_session, case.id)
    assert [i["kind"] for i in found] == ["video"] and "cut by meaning into 2 pieces" in found[0]["state"]
    failed = _asset(db_session, case, asset_type=PC.SOURCE_TYPE, found_during=UP.VIDEO_UPLOAD,
                    spec_json=json.dumps({"segment_error": "the segmenter found no meaningful piece"}))
    assert "not cut: the segmenter found no meaningful piece" in next(i for i in UP.uploads_of(db_session, case.id) if i["id"] == failed.id)["state"]


def test_a_photo_waiting_in_not_sure_says_so(db_session):
    case = _case(db_session)
    photo = _asset(db_session, case, asset_type="photo", found_during=OP.UPLOAD)
    plan = VisualPlan(case_id=case.id, blueprint_id=1, version=1)
    db_session.add(plan)
    db_session.commit()
    req = MvpRequirement(case_id=case.id, visual_plan_id=plan.id, requirement_key="B01.1", beat_id="B01", function="evidence",
                         entity_key="x", role_needed="evidence", priority="high", spec_json="{}")
    db_session.add(req)
    db_session.commit()
    db_session.add(MvpCandidate(requirement_id=req.id, visual_asset_id=photo.id, final_status="needs_review"))
    db_session.commit()
    assert UP.uploads_of(db_session, case.id)[0]["state"] == "waiting in Not sure for your decision (1 picture need)"
