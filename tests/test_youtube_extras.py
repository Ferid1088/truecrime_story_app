"""What a published YouTube video still needs from Studio (a film its end screen, a Short its related video): found however the video became public, made one per poll, shown pink while missing."""

import asyncio
import json
from datetime import timedelta
from uuid import uuid4

import pytest

from app.db.models import Case, PolicyEvent, Publication
from app.publishing.registry import PublicationRegistry
from app.utils import utc_now
from app.youtube_publishing import end_screens, extras, related_video
from app.youtube_publishing.config import youtube_config

pytestmark = pytest.mark.usefixtures("persian_schedule")


@pytest.fixture
def case(db_session):
    row = Case(canonical_title="Extras", slug=f"extras-{uuid4().hex[:8]}", language="en")
    db_session.add(row)
    db_session.commit()
    yield row
    db_session.rollback()
    db_session.query(PolicyEvent).filter_by(case_id=row.id).delete()
    db_session.query(Publication).filter_by(case_id=row.id).delete()
    db_session.delete(row)
    db_session.commit()


def _pub(db, case, kind, key, published_at=None, platform="youtube", remote="vid"):
    row = Publication(case_id=case.id, language="en", platform=platform, kind=kind, asset_key=key, status="published", remote_id=f"{remote}{key}", content_hash=uuid4().hex, published_at=published_at or utc_now())
    db.add(row)
    db.commit()
    return row


def _event(db, pub, decision, when=None):
    row = PolicyEvent(case_id=pub.case_id, language=pub.language, policy="publication", decision=decision, context_json=json.dumps({"publication_id": pub.id}))
    if when:
        row.created_at = when
    db.add(row)
    db.commit()


def test_only_a_check_that_found_something_missing_makes_the_lamp_pink_a_video_not_checked_yet_is_not_pink(db_session, case):
    film, short = _pub(db_session, case, "film", "V1"), _pub(db_session, case, "short", "C1")
    assert extras.missing_for_case(db_session, case.id) == {} and extras.unchecked_for_case(db_session, case.id) == {film.id, short.id}
    rows = {r["asset_key"]: r for r in PublicationRegistry(db_session).overview(case.id)}
    assert rows["V1"]["state"] == "published" and rows["V1"]["unchecked"] is True and rows["V1"]["missing"] is None
    _event(db_session, film, "youtube_end_screen_failed")
    _event(db_session, short, "youtube_related_video_failed")
    assert extras.missing_for_case(db_session, case.id) == {film.id: "end screen", short.id: "related video"}
    rows = {r["asset_key"]: r for r in PublicationRegistry(db_session).overview(case.id)}
    assert rows["V1"]["state"] == "incomplete" and rows["V1"]["missing"] == "end screen" and rows["C1"]["missing"] == "related video" and rows["V1"]["unchecked"] is False
    _event(db_session, film, "youtube_end_screen")
    _event(db_session, short, "youtube_related_video")
    assert extras.missing_for_case(db_session, case.id) == {}
    assert {r["state"] for r in PublicationRegistry(db_session).overview(case.id)} == {"published"}


def test_a_video_published_before_the_start_date_and_a_video_of_another_platform_are_left_alone(db_session, case):
    _pub(db_session, case, "film", "V1", published_at=youtube_config().end_screen.extras.since - timedelta(days=1))
    _pub(db_session, case, "film", "V2", platform="facebook")
    assert extras.missing_for_case(db_session, case.id) == {}


def test_the_next_one_is_a_film_before_a_short_and_a_failed_try_waits_for_the_retry_time(db_session, case, monkeypatch):
    short, film = _pub(db_session, case, "short", "C1"), _pub(db_session, case, "film", "V1")
    monkeypatch.setattr(extras, "_published", lambda db, case_id=None: db.query(Publication).filter_by(case_id=case.id).all())
    assert extras.next_todo(db_session).id == film.id
    _event(db_session, film, "youtube_end_screen_failed")
    assert extras.next_todo(db_session).id == short.id, "the film failed a moment ago and waits for the retry time"
    _event(db_session, short, "youtube_related_video_failed")
    assert extras.next_todo(db_session) is None
    _event(db_session, film, "youtube_end_screen_failed", when=utc_now() - timedelta(minutes=youtube_config().end_screen.extras.retry_minutes + 5))
    assert extras.next_todo(db_session).id == film.id, "a try that failed long ago is made again"


def test_one_missing_video_is_made_at_each_call_with_the_work_of_its_kind(db_session, case, monkeypatch):
    made = []
    monkeypatch.setattr(end_screens, "apply_after_public", lambda pid: made.append(("film", pid)) or "applied")
    monkeypatch.setattr(related_video, "apply_after_public", lambda pid: made.append(("short", pid)) or "applied")
    monkeypatch.setattr(extras, "next_todo", lambda db: db.query(Publication).filter_by(case_id=case.id, kind="short").first())
    short = _pub(db_session, case, "short", "C1")
    calls = iter([short, None])
    monkeypatch.setattr(extras, "next_todo", lambda db: next(calls))
    assert asyncio.run(extras.run_pending(db_session)) == [short.id] and made == [("short", short.id)]
    monkeypatch.setattr(extras, "next_todo", lambda db: None)
    assert asyncio.run(extras.run_pending(db_session)) == []


def test_what_a_check_found_missing_is_looked_at_before_the_videos_not_checked_yet(db_session, case, monkeypatch):
    film, short = _pub(db_session, case, "film", "V1"), _pub(db_session, case, "short", "C1")
    monkeypatch.setattr(extras, "_published", lambda db, case_id=None: db.query(Publication).filter_by(case_id=case.id).all())
    _event(db_session, short, "youtube_related_video_failed", when=utc_now() - timedelta(minutes=youtube_config().end_screen.extras.retry_minutes + 5))
    assert extras.next_todo(db_session).id == short.id
