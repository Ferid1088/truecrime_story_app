"""The videos the owner names for a case become film candidates that pass the rights gate."""

from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest

from app.db.models import Case, VideoSource
from app.documentary.visuals import owner_videos as OV
from app.services.video_rights import RightsRefused, VideoRightsGate


def details(url: str) -> dict:
    return {"title": "Ein Film", "channel": "Ein Kanal", "channel_url": "https://www.youtube.com/channel/x", "duration": 300, "upload_date": "20260518",
            "description": "text"}


@pytest.fixture
def case(db_session):
    row = Case(canonical_title="Scratch: owner videos", slug=f"scratch-ov-{uuid4().hex[:8]}", status="new", language="en", origin="scratch")
    db_session.add(row)
    db_session.commit()
    yield row
    db_session.query(VideoSource).filter_by(case_id=row.id).delete()
    db_session.query(Case).filter_by(id=row.id).delete()
    db_session.commit()


def test_a_named_video_is_a_film_candidate_that_passes_the_rights_gate_and_a_research_only_row_is_changed(db_session, case):
    db_session.add(VideoSource(case_id=case.id, video_id="5-ysbRyOMOE", platform="youtube", url="u", title="t", use="research_only", transcript_status="discovered"))
    db_session.commit()
    rows = asyncio.run(OV.add(db_session, case, ["https://www.youtube.com/watch?v=5-ysbRyOMOE", "https://youtu.be/M4ozNAPOKO8"], reader=details))
    assert [r.video_id for r in rows] == ["5-ysbRyOMOE", "M4ozNAPOKO8"] and db_session.query(VideoSource).filter_by(case_id=case.id).count() == 2
    for row in rows:
        assert row.use == "film_candidate" and row.published_at == "2026-05-18" and row.duration_seconds == 300 and row.url.startswith("https://www.youtube.com/watch?v=")
        VideoRightsGate().require(row, None)


def test_a_link_that_is_not_a_youtube_video_is_refused(db_session, case):
    with pytest.raises(OV.OwnerVideoError):
        asyncio.run(OV.add(db_session, case, ["https://example.com/watch?v=M4ozNAPOKO8"], reader=details))
    with pytest.raises(RightsRefused):
        VideoRightsGate().require(VideoSource(use="research_only", use_reason="x", rights_status="unknown"), None)
