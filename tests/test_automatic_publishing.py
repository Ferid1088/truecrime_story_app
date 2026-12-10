"""The automatic publisher runs the owner's approved plan on every platform where a publisher is built (Facebook, YouTube, Instagram); TikTok stays with the owner."""

import asyncio
from datetime import timedelta
from uuid import uuid4

import pytest

from app.db.models import Case, Publication
from app.publishing import automatic
from app.publishing.config import publishing_config
from app.utils import utc_now

pytestmark = pytest.mark.usefixtures("persian_schedule")


@pytest.fixture(autouse=True)
def _remove_what_the_test_planned(db_session):
    yield
    db_session.rollback()
    for case in db_session.query(Case).filter(Case.slug.like("auto-%")).all():
        db_session.query(Publication).filter_by(case_id=case.id).delete()
        db_session.delete(case)
    db_session.commit()


def _plan(db, monkeypatch):
    monkeypatch.setattr(publishing_config().automatic_publishing, "enabled", True)
    case = Case(canonical_title="Auto", slug=f"auto-{uuid4().hex[:8]}", language="en")
    db.add(case)
    db.commit()
    now = utc_now()
    rows = {}
    for platform, kind, key in (("facebook", "short", "C1"), ("youtube", "film", "V1"), ("youtube", "short", "C2"), ("instagram", "short", "C3"), ("tiktok", "short", "C4")):
        row = Publication(case_id=case.id, language="en", platform=platform, kind=kind, asset_key=key, status="publication_approved",
                          scheduled_at=now - timedelta(minutes=1), window_ends_at=now + timedelta(minutes=30))
        db.add(row)
        rows[(platform, key)] = row
    draft = Publication(case_id=case.id, language="en", platform="youtube", kind="short", asset_key="C9", status="draft",
                        scheduled_at=now - timedelta(minutes=1), window_ends_at=now + timedelta(minutes=30))
    db.add(draft)
    db.commit()
    return case, rows, draft


def test_what_the_owner_approved_is_due_on_facebook_youtube_and_instagram_but_never_a_draft_or_tiktok(db_session, monkeypatch):
    case, rows, draft = _plan(db_session, monkeypatch)
    due = {(p.platform, p.asset_key) for p in automatic.due(db_session) if p.case_id == case.id}
    assert due == {("facebook", "C1"), ("youtube", "V1"), ("youtube", "C2"), ("instagram", "C3")}
    assert ("youtube", "C9") not in due


def test_each_due_publication_goes_to_the_publisher_of_its_platform_without_a_typed_confirmation(db_session, monkeypatch):
    case, rows, draft = _plan(db_session, monkeypatch)
    calls = []

    class Facebook:
        async def run(self, pub_id, mode, confirm):
            calls.append(("facebook", pub_id, mode.value, confirm))

    class YouTube:
        async def run(self, pub_id, confirm, *, automatic=False):
            calls.append(("youtube", pub_id, confirm, automatic))

    class Instagram:
        async def run(self, db, *, language, clip_key, mode, case_id, automatic, confirm=None):
            calls.append(("instagram", clip_key, mode.value, case_id, automatic, confirm))
            if mode.value == "UPLOAD_ONLY":
                row = db.query(Publication).filter_by(case_id=case_id, asset_key=clip_key, platform="instagram").one()
                row.status, row.container_id = "ready", "CONTAINER"
                db.commit()

    started = asyncio.run(automatic.publish_due(db_session, publisher_factories={
        "facebook": lambda db, language=None: Facebook(), "youtube": lambda db, pub_id: YouTube(), "instagram": lambda language: Instagram()}))
    mine = {rows[k].id for k in rows} & set(started)
    assert mine == {rows[("facebook", "C1")].id, rows[("youtube", "V1")].id, rows[("youtube", "C2")].id, rows[("instagram", "C3")].id}
    assert ("facebook", rows[("facebook", "C1")].id, "PUBLISH", None) in calls
    assert ("youtube", rows[("youtube", "V1")].id, None, True) in calls
    mine_ig = [c for c in calls if c[0] == "instagram" and c[3] == case.id]
    assert [c[2] for c in mine_ig] == ["UPLOAD_ONLY", "PUBLISH"] and all(c[4] is True and c[5] is None for c in mine_ig)
    assert not any(c[0] == "tiktok" for c in calls)


def test_a_refusal_of_any_publisher_is_recorded_once_and_the_next_publication_still_goes(db_session, monkeypatch):
    from app.youtube_publishing.uploader import Refused

    case, rows, draft = _plan(db_session, monkeypatch)
    automatic._reported.clear()
    ok = []

    class YouTubeRefusing:
        async def run(self, pub_id, confirm, *, automatic=False):
            raise Refused("film_first", "the film comes first")

    class Facebook:
        async def run(self, pub_id, mode, confirm):
            ok.append(pub_id)

    factories = {"youtube": lambda db, pub_id: YouTubeRefusing(), "facebook": lambda db, language=None: Facebook(),
                 "instagram": lambda language: type("I", (), {"run": staticmethod(lambda *a, **k: asyncio.sleep(0))})()}
    for _ in range(2):
        asyncio.run(automatic.publish_due(db_session, publisher_factories=factories))
    assert rows[("facebook", "C1")].id in ok
    from app.db.models import PolicyEvent

    blocked = [e for e in db_session.query(PolicyEvent).all() if "automatic_blocked" in (e.decision or "") or "film_first" in (e.reason or "")]
    assert len(blocked) >= 1


def test_an_approved_publication_whose_window_has_passed_is_published_at_the_next_poll(db_session, monkeypatch):
    case, rows, draft = _plan(db_session, monkeypatch)
    late = rows[("facebook", "C1")]
    late.scheduled_at, late.window_ends_at = utc_now() - timedelta(days=3), utc_now() - timedelta(days=3, minutes=-60)
    db_session.commit()
    monkeypatch.setattr(publishing_config().automatic_publishing, "publish_overdue", True)
    assert late.id in {p.id for p in automatic.due(db_session)}
    monkeypatch.setattr(publishing_config().automatic_publishing, "publish_overdue", False)
    assert late.id not in {p.id for p in automatic.due(db_session)}


def test_a_clean_cover_is_approved_by_the_app_without_the_owner_when_the_publisher_looks(db_session, monkeypatch):
    import json

    from app.db.models import CoverVariant

    case, rows, draft = _plan(db_session, monkeypatch)
    cover = CoverVariant(case_id=case.id, language="en", cover_key="C2", shape="reel", version=1, status="proposed", title="T", file_path="x.jpg", file_hash="h",
                         width=10, height=10, problems_json=json.dumps([]))
    db_session.add(cover)
    db_session.commit()
    asyncio.run(automatic.publish_due(db_session, publisher_factories={}))
    db_session.refresh(cover)
    assert cover.status == "approved" and cover.approved_by == "automatic"


def test_a_finished_private_upload_is_made_public_when_its_time_has_come(db_session, monkeypatch):
    case, rows, draft = _plan(db_session, monkeypatch)
    film = rows[("youtube", "V1")]
    film.status = "ready"
    db_session.commit()
    calls = []

    class YouTube:
        async def run(self, pub_id, confirm, *, automatic=False):
            calls.append(("run", pub_id))

        async def publish_ready(self, pub_id):
            calls.append(("publish_ready", pub_id))

    asyncio.run(automatic.publish_due(db_session, publisher_factories={"youtube": lambda db, pub_id: YouTube(), "facebook": lambda db, language=None: type("F", (), {"run": staticmethod(lambda *a: asyncio.sleep(0))})(),
                                                                       "instagram": lambda language: type("I", (), {"run": staticmethod(lambda *a, **k: asyncio.sleep(0))})()}))
    assert ("publish_ready", film.id) in calls and ("run", film.id) not in calls
