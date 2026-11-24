"""The Shorts of a case in the app: one film job makes one language, so the Shorts page shows the newest finished film of EACH language, not only the last film that finished."""

import json

import pytest

from app.db.models import Case, DocumentaryJob, RenderedShort, ShortCandidate
from app.shortform.api import short_form_workspace


@pytest.fixture
def case(db_session):
    row = Case(canonical_title="Workspace Rules", slug="workspace-rules-test", language="en")
    db_session.add(row)
    db_session.commit()
    yield row
    db_session.query(RenderedShort).filter_by(case_id=row.id).delete()
    db_session.query(ShortCandidate).filter_by(case_id=row.id).delete()
    db_session.query(DocumentaryJob).filter_by(case_id=row.id).delete()
    db_session.delete(row)
    db_session.commit()


def film(db, case, language, shorts, status="completed"):
    job = DocumentaryJob(case_id=case.id, status=status, languages_json=json.dumps([language]))
    db.add(job)
    db.flush()
    for index in range(shorts):
        candidate = ShortCandidate(case_id=case.id, film_job_id=job.id, stable_key=f"{language}{job.id}-{index}")
        db.add(candidate)
        db.flush()
        db.add(RenderedShort(case_id=case.id, candidate_id=candidate.id, film_job_id=job.id, language=language, approval_state="pending"))
    db.commit()
    return job


def test_the_page_shows_the_shorts_of_every_language_and_only_the_newest_film_of_each(db_session, case):
    film(db_session, case, "en", 2)                    # an older English film: its Shorts are not current any more
    newest_en = film(db_session, case, "en", 3)
    film(db_session, case, "de", 4)
    last = film(db_session, case, "fr", 1)
    page = short_form_workspace(case.id, db_session)
    counts = {}
    for render in page["renders"]:
        counts[render["language"]] = counts.get(render["language"], 0) + 1
    assert counts == {"en": 3, "de": 4, "fr": 1}
    assert page["case"]["job_id"] == last.id and newest_en.id != last.id
