"""Case-level actions use the shared preview/apply boundary."""

import asyncio

import pytest

from app.db.models import Case, CaseTitleCandidate
from app.services.stage_control import StageControlError, StageControlService


def _case(db):
    case = Case(canonical_title="Preview case", slug="preview-case-control")
    db.add(case)
    db.flush()
    candidate = CaseTitleCandidate(
        case_id=case.id, language="en", title="The Preview Case",
        title_norm="the preview case", status="candidate",
    )
    db.add(candidate)
    db.commit()
    return case, candidate


def test_naming_action_previews_then_applies_and_no_thumbnail_action_exists(db_session, monkeypatch):
    case, candidate = _case(db_session)
    service = StageControlService(db_session)

    naming_preview = service.preview_case_action(case.id, "naming_approve", candidate.id)
    assert naming_preview["scope"][0]["type"] == "naming_approve"
    assert naming_preview["estimated_provider_calls"]["total"] == 0

    def approve(db, _case, candidate_id, *, revise=False):
        row = db.get(CaseTitleCandidate, candidate_id)
        row.status = "selected"
        db.commit()
        return None

    monkeypatch.setattr("app.naming.agent.approve_candidate", approve)
    naming_result = asyncio.run(service.apply_case_action(naming_preview["preview_id"], case_id=case.id))
    assert naming_result["status"] == "completed"
    assert naming_result["changed_outside_scope"] == []
    assert db_session.get(CaseTitleCandidate, candidate.id).status == "selected"

    with pytest.raises(StageControlError):
        service.preview_case_action(case.id, "thumbnail_reject", candidate.id)          # the app makes no thumbnail any more
