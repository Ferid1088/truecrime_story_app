import pytest
from fastapi.testclient import TestClient
from uuid import uuid4

from app.db.models import Case
from app.documentary.mvp import review as RV
from app.main import app


def _case(db):
    case = Case(canonical_title="Review proof", slug=f"rv-{uuid4().hex[:8]}", language="en")
    db.add(case)
    db.commit()
    return case


def _to_validating(db, case, tmp_path):
    review = RV.open_review(db, case.id, "en")
    RV.advance(db, review, "PRODUCING")
    RV.advance(db, review, "VALIDATING")
    film = tmp_path / "film.mp4"
    film.write_bytes(b"film-bytes")
    return review, film


def test_state_machine_matches_the_configured_states():
    assert set(RV.states()) == set(RV.TRANSITIONS)


def test_a_failed_validation_never_reaches_the_owner(db_session, tmp_path):
    review, film = _to_validating(db_session, _case(db_session), tmp_path)
    RV.submit_for_review(db_session, review, production_script_id=None, render_path=film,
                         validation={"review_ready": False, "blocking": ["black"]})
    assert review.state == "PRODUCING"
    with pytest.raises(RV.ReviewError):
        RV.advance(db_session, review, "AWAITING_OWNER_REVIEW")


def test_passed_validation_waits_for_the_owner_and_blocks_further_production(db_session, tmp_path):
    case = _case(db_session)
    review, film = _to_validating(db_session, case, tmp_path)
    RV.submit_for_review(db_session, review, production_script_id=None, render_path=film,
                         validation={"review_ready": True})
    assert review.state == "AWAITING_OWNER_REVIEW"
    with pytest.raises(RV.ReviewError, match="awaiting owner review"):
        RV.guard_no_progress_past_review(db_session, case.id, "en")
    with pytest.raises(RV.ReviewError):
        RV.advance(db_session, review, "APPROVED")        # only the owner decides
    assert not RV.english_approved(db_session, case.id)


def test_owner_decision_pins_the_checksum_and_a_changed_file_voids_it(db_session, tmp_path):
    case = _case(db_session)
    review, film = _to_validating(db_session, case, tmp_path)
    RV.submit_for_review(db_session, review, production_script_id=None, render_path=film,
                         validation={"review_ready": True})
    with pytest.raises(RV.ReviewError, match="different render"):
        RV.decide(db_session, review, "APPROVED", render_sha256="0" * 64)
    RV.decide(db_session, review, "APPROVED", "good", review.render_sha256)
    assert RV.english_approved(db_session, case.id)
    film.write_bytes(b"re-rendered")
    assert RV.invalidate_if_changed(db_session, review, film) is True
    assert not RV.english_approved(db_session, case.id)


def test_revision_required_returns_to_production(db_session, tmp_path):
    review, film = _to_validating(db_session, _case(db_session), tmp_path)
    RV.submit_for_review(db_session, review, production_script_id=None, render_path=film,
                         validation={"review_ready": True})
    RV.decide(db_session, review, "REVISION_REQUIRED", "pace too slow")
    RV.advance(db_session, review, "PRODUCING")
    assert review.state == "PRODUCING"


def test_decision_endpoint_conflicts_outside_the_review_state(db_session):
    case = _case(db_session)
    review = RV.open_review(db_session, case.id, "en")
    client = TestClient(app)
    r = client.post(f"/api/mvp/reviews/{review.id}/decision", json={"decision": "APPROVED"})
    assert r.status_code == 409


def test_a_new_run_starts_the_review_over_but_never_touches_a_decision(db_session, tmp_path):
    case = _case(db_session)
    review, film = _to_validating(db_session, case, tmp_path)
    RV.submit_for_review(db_session, review, production_script_id=None, render_path=film,
                         validation={"review_ready": False, "blocking": ["a black stretch of 77.25s"]})
    assert review.state == "PRODUCING" and review.render_sha256 and "77.25" in review.validation_json
    RV.supersede(db_session, case.id, "en")                # a new run directs the film again
    db_session.refresh(review)
    assert review.state == "IMPLEMENTING" and review.render_sha256 is None and review.validation_json == "{}"
    RV.advance(db_session, review, "PRODUCING")
    RV.advance(db_session, review, "VALIDATING")
    RV.submit_for_review(db_session, review, production_script_id=None, render_path=film,
                         validation={"review_ready": True, "blocking": []})
    RV.decide(db_session, review, "APPROVED", render_sha256=review.render_sha256)
    RV.supersede(db_session, case.id, "en")                # the owner's decision stays
    db_session.refresh(review)
    assert review.state == "APPROVED" and review.render_sha256


def test_the_owner_can_approve_a_film_the_checks_held_back_on_its_exact_file(db_session, tmp_path):
    case = _case(db_session)
    review, film = _to_validating(db_session, case, tmp_path)
    RV.submit_for_review(db_session, review, production_script_id=None, render_path=film,
                         validation={"review_ready": False, "blocking": ["3 graphic item(s) shown more than once"]})
    assert review.state == "PRODUCING"
    with pytest.raises(RV.ReviewError, match="different render"):
        RV.approve_with_findings(db_session, review, "0" * 64)
    RV.approve_with_findings(db_session, review, review.render_sha256, "watched it")
    assert RV.english_approved(db_session, case.id)
    assert "3 graphic item(s) shown more than once" in review.owner_note and "watched it" in review.owner_note
    with pytest.raises(RV.ReviewError, match="only a rendered film"):
        RV.approve_with_findings(db_session, review, review.render_sha256)


def test_a_film_that_waits_for_review_is_decided_the_usual_way_not_with_findings(db_session, tmp_path):
    review, film = _to_validating(db_session, _case(db_session), tmp_path)
    RV.submit_for_review(db_session, review, production_script_id=None, render_path=film, validation={"review_ready": True})
    with pytest.raises(RV.ReviewError, match="only a rendered film"):
        RV.approve_with_findings(db_session, review, review.render_sha256)


def test_a_new_render_of_an_approved_language_starts_a_new_review_instead_of_failing_on_the_old_approval(db_session, tmp_path):
    case = _case(db_session)
    review, film = _to_validating(db_session, case, tmp_path)
    RV.submit_for_review(db_session, review, production_script_id=None, render_path=film,
                         validation={"review_ready": True, "blocking": []})
    RV.decide(db_session, review, "APPROVED", render_sha256=review.render_sha256)
    fresh = RV.open_review(db_session, case.id, "en")
    assert fresh.id != review.id and fresh.state == "IMPLEMENTING"
    RV.advance(db_session, fresh, "PRODUCING")
    assert RV.current(db_session, case.id, "en").id == fresh.id and review.state == "APPROVED"
