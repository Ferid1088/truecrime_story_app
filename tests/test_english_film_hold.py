"""The owner's one-time hold after the English film: armed, turned on by the first finished English film, holds every new start and every publication, released with one call and then used up."""

import json
import uuid

import pytest

from app.db.models import Case, DocumentaryJob
from app.services import english_hold as H
from app.worker import claim_next_job

pytestmark = pytest.mark.usefixtures("persian_schedule")


@pytest.fixture(autouse=True)
def clean_hold(db_session):
    """The hold is one row that outlives a test; no other test may find it on."""
    from app.db.models import AppSetting

    def wipe():
        db_session.rollback()
        db_session.query(AppSetting).filter_by(key=H.KEY).delete()
        db_session.commit()

    wipe()
    yield
    wipe()


def _case(db):
    case = Case(canonical_title=f"hold {uuid.uuid4().hex[:6]}", slug=f"hold-{uuid.uuid4().hex[:8]}")
    db.add(case)
    db.commit()
    return case


def _job(db, case, languages=("en",)):
    job = DocumentaryJob(case_id=case.id, mode="full", languages_json=json.dumps(list(languages)), status="queued")
    db.add(job)
    db.commit()
    return job


def test_nothing_is_held_until_the_owner_arms_it_and_an_english_film_finishes(db_session):
    case = _case(db_session)
    assert H.status(db_session)["state"] is None and H.trip(db_session, case.id, 1, ["en"]) is None
    H.arm(db_session, "owner")
    assert H.trip(db_session, case.id, 1, ["de"]) is None and not H.holding(db_session)          # a German film does not turn it on
    held = H.trip(db_session, case.id, 7, ["en"])
    assert held["holding"] is True and held["case_id"] == case.id and held["job_id"] == 7 and held["message"] == "Paused: waiting for the owner to review the English film"


def test_while_held_no_film_job_is_claimed_and_the_release_uses_the_hold_up(db_session):
    job = _job(db_session, _case(db_session))
    H.arm(db_session, "owner")
    H.trip(db_session, job.case_id, job.id, ["en"])
    assert claim_next_job(db_session, "w-test") is None
    released = H.release(db_session, "owner")
    assert released["holding"] is False and released["state"] == "released"
    assert claim_next_job(db_session, "w-test") == job.id
    assert H.trip(db_session, job.case_id, 9, ["en"]) is None, "one time: a second English film does not hold again"


def test_a_release_without_a_hold_and_an_arm_during_a_hold_are_refused(db_session):
    with pytest.raises(H.HoldError):
        H.release(db_session, "owner")
    H.arm(db_session, "owner")
    H.trip(db_session, 1, 1, ["en"])
    with pytest.raises(H.HoldError):
        H.arm(db_session, "owner")


def test_while_held_no_short_is_claimed_and_nothing_is_published(db_session):
    from app.publishing.registry import PublicationRegistry
    from app.shortform.pipeline import claim_next_short_job

    H.arm(db_session, "owner")
    assert PublicationRegistry(db_session)._stopped() is False
    H.trip(db_session, 1, 1, ["en"])
    assert claim_next_short_job(db_session, "w-test") is None
    assert PublicationRegistry(db_session)._stopped() is True


def test_a_running_autopilot_pass_makes_no_step_while_held(db_session):
    import asyncio

    from app.autopilot import state as S
    from app.autopilot.runner import AutopilotRunner
    from app.db.models import AutopilotRun

    case = _case(db_session)
    run = AutopilotRun(case_id=case.id, languages_json='["en"]', steps_json=json.dumps(S.initial_steps()))
    db_session.add(run)
    db_session.commit()
    H.arm(db_session, "owner")
    H.trip(db_session, case.id, 1, ["en"])
    before = run.steps_json
    assert asyncio.run(AutopilotRunner(lambda: db_session).advance(db_session, run)) is False
    assert run.steps_json == before and run.status != "completed"


def test_the_routes_show_arm_hold_and_release(client, db_session):
    assert client.get("/api/control/english-film-hold").json()["holding"] is False
    assert client.post("/api/control/english-film-hold/release", json={}).status_code == 409
    assert client.post("/api/control/english-film-hold/arm", json={}).json()["state"] == "armed"
    H.trip(db_session, 1, 1, ["en"])
    assert client.get("/api/control/english-film-hold").json()["holding"] is True
    assert client.post("/api/control/english-film-hold/release", json={}).json()["state"] == "released"
