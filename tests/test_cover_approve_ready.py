"""Covers rendered before the rule applied, or while their texts waited, are approved by the app's own rule once they have no problem and their texts are released."""

import json
from uuid import uuid4

from app.db.models import Case, CoverVariant
from app.covers import variants as V


def _case(db):
    case = Case(canonical_title="Covers", slug=f"cv-{uuid4().hex[:8]}", language="en")
    db.add(case)
    db.commit()
    return case


def _variant(db, case, language, key, shape, version=1, problems=()):
    row = CoverVariant(case_id=case.id, language=language, cover_key=key, shape=shape, version=version, status="proposed", title="T",
                       file_path="x.jpg", file_hash="h", width=10, height=10, problems_json=json.dumps(list(problems)))
    db.add(row)
    db.commit()
    return row


def test_the_newest_clean_version_of_an_uploaded_shape_is_approved_in_a_language_whose_texts_are_released(db_session, monkeypatch):
    monkeypatch.setitem(V.T.settings()["approval"], "layout_problems_block", True)          # the owner's rule of 2026-11-30 lets a layout problem through; this test is about the rule with the block on
    case = _case(db_session)
    old, new = _variant(db_session, case, "de", "C2", "reel", 1), _variant(db_session, case, "de", "C2", "reel", 2)
    feed, flawed = _variant(db_session, case, "de", "C2", "feed"), _variant(db_session, case, "de", "C3", "reel", problems=["title too long"])
    done = V.approve_ready(db_session, case)
    assert [r.id for r in done] == [new.id]
    for row in (old, feed, flawed):
        db_session.refresh(row)
    assert (old.status, feed.status, flawed.status) == ("proposed", "proposed", "proposed")
    assert new.approved_by == "automatic"


def test_a_language_the_owner_reviews_waits_for_the_release_of_its_texts(db_session, monkeypatch):
    from app.core.ai_config import ai_config

    monkeypatch.setattr(ai_config.covers_settings(), "text_review_languages", ["en"])
    case = _case(db_session)
    english = _variant(db_session, case, "en", "C2", "reel")
    assert V.approve_ready(db_session, case) == []
    db_session.refresh(english)
    assert english.status == "proposed"


def test_a_shape_that_already_has_an_approved_version_is_left_alone(db_session):
    case = _case(db_session)
    first = _variant(db_session, case, "de", "C2", "reel", 1)
    V.approve(db_session, first.id, actor="owner")
    newer = _variant(db_session, case, "de", "C2", "reel", 2)
    assert V.approve_ready(db_session, case) == []
    db_session.refresh(newer)
    assert newer.status == "proposed"
