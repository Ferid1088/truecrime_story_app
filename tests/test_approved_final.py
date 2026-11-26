"""A final text that was set aside (retired) is no longer the approved text of its language, however it was approved before."""

import json

from app.autopilot.runner import approved_final
from app.db.models import Case, StoryVersion
from app.utils import utc_now


def test_a_retired_approved_final_is_not_the_approved_final(db_session):
    case = Case(canonical_title="Retired approval", slug="retired-approval", language="en")
    db_session.add(case)
    db_session.commit()
    final = StoryVersion(case_id=case.id, version=1, kind="final", language="en", story_text="x", narrative_angle="{}",
                         status="ready", approved_by="automatic", approved_at=utc_now(), narrative_structure=json.dumps({}))
    db_session.add(final)
    db_session.commit()
    assert approved_final(db_session, case.id, "en").id == final.id
    final.status = "retired"
    db_session.commit()
    assert approved_final(db_session, case.id, "en") is None
