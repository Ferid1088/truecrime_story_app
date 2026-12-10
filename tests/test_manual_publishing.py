"""The owner's publish buttons: one film or Short on one platform, now. The same publisher as the automatic one; what happened is kept as events the Studio shows (running, done, failed with the reason)."""

import asyncio
from uuid import uuid4

import pytest

from app.db.models import Case, PolicyEvent, Publication
from app.publishing import automatic, manual
from app.publishing.registry import PublicationRegistry, PublishingRefused

pytestmark = pytest.mark.usefixtures("persian_schedule")


@pytest.fixture
def case(db_session):
    row = Case(canonical_title="Manual", slug=f"manual-{uuid4().hex[:8]}", language="en")
    db_session.add(row)
    db_session.commit()
    yield row
    db_session.rollback()
    db_session.query(PolicyEvent).filter_by(case_id=row.id).delete()
    db_session.query(Publication).filter_by(case_id=row.id).delete()
    db_session.delete(row)
    db_session.commit()


def _pub(db, case, status="publication_approved", platform="youtube", kind="short", key="C1", **kw):
    row = Publication(case_id=case.id, language="en", platform=platform, kind=kind, asset_key=key, status=status, **kw)
    db.add(row)
    db.commit()
    return row


def _publisher(monkeypatch, work):
    def make(db, pub, factory):
        async def run():
            await work(db, pub)
        return run
    monkeypatch.setattr(automatic, "PUBLISHERS", {**automatic.PUBLISHERS, "youtube": make})


def test_a_click_that_publishes_is_written_as_done_and_the_button_has_nothing_left_to_report(db_session, case, monkeypatch):
    pub = _pub(db_session, case)

    async def publish(db, row):
        row.status = "published"
        db.commit()

    _publisher(monkeypatch, publish)
    asyncio.run(manual.run(pub.id))
    db_session.expire_all()
    assert manual.last_events(db_session, case.id)[pub.id][0] == manual.DONE
    row = next(r for r in PublicationRegistry(db_session).overview(case.id) if r["id"] == pub.id)
    assert row["state"] == "published" and row["manual"] is None


def test_a_click_that_fails_keeps_the_reason_for_the_red_button(db_session, case, monkeypatch):
    pub = _pub(db_session, case)

    async def refuse(db, row):
        raise RuntimeError("the channel refused the upload")

    _publisher(monkeypatch, refuse)
    asyncio.run(manual.run(pub.id))
    db_session.expire_all()
    row = next(r for r in PublicationRegistry(db_session).overview(case.id) if r["id"] == pub.id)
    assert row["manual"] == {"state": "failed", "reason": "RuntimeError: the channel refused the upload"}


def test_a_publication_that_is_published_running_or_has_no_destination_is_refused_before_any_call(db_session, case):
    done = _pub(db_session, case, status="published", key="C1")
    with pytest.raises(PublishingRefused, match="already published"):
        manual.prepare(db_session, case.id, "en", "youtube", "short", done.asset_key)
    busy = _pub(db_session, case, status="uploading", key="C2")
    with pytest.raises(PublishingRefused, match="right now"):
        manual.prepare(db_session, case.id, "en", "youtube", "short", busy.asset_key)
    with pytest.raises(PublishingRefused, match="cannot be published to instagram"):
        manual.prepare(db_session, case.id, "en", "instagram", "film", "V1")


def test_the_route_answers_409_with_the_reasons_and_keeps_them_next_to_the_button(db_session, case, client):
    _pub(db_session, case, status="published", key="C1")
    answer = client.post(f"/api/cases/{case.id}/publishing/en/publish-now", json={"platform": "youtube", "kind": "short", "asset_key": "C1"})
    assert answer.status_code == 409 and "already published" in answer.json()["detail"]["message"]
    rows = client.get(f"/api/cases/{case.id}/publishing-overview").json()["publications"]
    assert rows[0]["manual"] is None, "a published one shows green, not the old refusal"
