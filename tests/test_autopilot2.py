"""Autopilot2: the owner's English story and links become a case with its approved final, its sources and a run that skips research and story writing; the main Autopilot is unchanged."""

from __future__ import annotations

import asyncio
import json
import uuid

import pytest
from conftest import _delete_case_tree

from app.autopilot import runner as R
from app.autopilot import service as SV
from app.autopilot2 import sources as SRC
from app.autopilot2.service import Autopilot2, Autopilot2Error, Submission
from app.core.ai_config import ai_config
from app.db.models import AutopilotRun, Case, DocumentaryJob, Fact, Source, VideoSource
from app.providers.generation.base import GenerationError, GenerationResult
from app.services.owner_story import owner_story_of

SENTENCES = [f"On day {n} Frances Crawford walked past the old stone wall at Upper Lockyer and nothing was said." for n in range(1, 130)]
TEXT = "\n\n".join(SENTENCES)


class Facts:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    async def generate_structured(self, role, system, user, **extra):
        self.calls.append(json.loads(user))
        if self.fail:
            raise GenerationError("unavailable", "provider down")
        data = {"facts": [{"claim": "Frances walked past the wall", "category": "context", "supporting_text": SENTENCES[0], "people": ["Frances Crawford"], "locations": ["Upper Lockyer"]}]}
        return data, GenerationResult(text=json.dumps(data), model="fake", provider="fake")


def video_reader(url):
    return {"title": "Press conference", "channel": "County Sheriff", "channel_url": "https://www.youtube.com/@sheriff", "description": "", "upload_date": "20240801", "duration": 600}


def broken_reader(url):
    raise RuntimeError("video unavailable")


@pytest.fixture
def launched(monkeypatch):
    ids = []
    monkeypatch.setattr(SV, "launch", ids.append)
    monkeypatch.setattr(SV, "estimate_for_case", lambda db, case, languages: {"languages": languages})
    return ids


@pytest.fixture
def made(db_session):
    cases = []
    yield cases
    db_session.rollback()
    for case_id in cases:
        _delete_case_tree(db_session, case_id)


def sub(**more) -> Submission:
    return Submission(**{"title": f"Murder of Frances {uuid.uuid4().hex[:6]}", "resolution_status": "SOLVED", "story": TEXT, **more})


def test_parse_reads_categories_youtube_default_and_drops_repeats():
    lines = SRC.parse("https://example.org/a\n\nphoto | https://example.org/p.jpg\nofficial: https://sheriff.example/press\nhttps://www.youtube.com/watch?v=abcdefghijk\nhttps://example.org/a")
    assert [(x.category, x.url) for x in lines] == [("article", "https://example.org/a"), ("photo", "https://example.org/p.jpg"),
                                                    ("official", "https://sheriff.example/press"), ("video", "https://www.youtube.com/watch?v=abcdefghijk")]


@pytest.mark.parametrize("text", ["not a link", "radio | https://example.org/x", "ftp://example.org/x", "https:///nohost"])
def test_parse_names_the_line_it_cannot_use(text):
    with pytest.raises(SRC.SourceError):
        SRC.parse(text)


def test_submit_makes_an_autopilot2_case_with_the_owner_story_and_sources_and_no_run_when_not_started(db_session, launched, made):
    gen = Facts()
    out = asyncio.run(Autopilot2(db_session, gen, video_reader).submit(sub(sources="photo | https://example.org/p.jpg\nhttps://www.youtube.com/watch?v=abcdefghijk", film_max_minutes=95, start=False)))
    made.append(out["case_id"])
    case = db_session.get(Case, out["case_id"])
    assert case.origin == "autopilot2" and case.language == "en" and case.resolution_status == "SOLVED" and case.film_max_minutes == 95
    assert owner_story_of(db_session, case.id).story_text == TEXT and len(gen.calls) == 1
    rows = db_session.query(Source).filter_by(case_id=case.id).order_by(Source.id).all()
    assert [(r.source_type, r.reliability_score, r.retrieval_method) for r in rows] == [("other", 0.95, "owner_supplied"), ("youtube", 0.95, "owner_supplied")]
    assert db_session.query(VideoSource).filter_by(case_id=case.id).count() == 1 and out["sources"]["videos_added"] == 1
    assert out["run_id"] is None and launched == [] and db_session.query(AutopilotRun).filter_by(case_id=case.id).count() == 0
    phases = {p["key"]: p["status"] for p in out["phases"]}
    assert phases["story"] == "done" and phases["sources"] == "done" and phases["picture_review"] == "pending" and phases["films"] == "pending"


def test_a_started_case_opens_one_run_for_the_autopilot_languages_plus_swedish_and_a_second_start_is_refused(db_session, launched, made):
    out = asyncio.run(Autopilot2(db_session, Facts()).submit(sub(resolution_status="UNSOLVED")))
    made.append(out["case_id"])
    run = db_session.get(AutopilotRun, out["run_id"])
    assert json.loads(run.languages_json) == [*SV.default_languages(), "sv"] and launched == [run.id] and out["case"]["resolution_status"] == "UNSOLVED"
    with pytest.raises(Autopilot2Error, match="already going"):
        Autopilot2(db_session).start(db_session.get(Case, out["case_id"]))


def test_a_failed_video_read_is_recorded_and_reported_not_hidden(db_session, launched, made):
    out = asyncio.run(Autopilot2(db_session, Facts(), broken_reader).submit(sub(sources="https://www.youtube.com/watch?v=abcdefghijk", start=False)))
    made.append(out["case_id"])
    failed = out["sources"]["videos_failed"]
    assert out["sources"]["videos_added"] == 0 and "video unavailable" in failed[0]["reason"]
    assert "could not be read" in db_session.query(Source).filter_by(case_id=out["case_id"]).one().retrieval_notes


@pytest.mark.parametrize("change,message", [({"story": "  "}, "empty"), ({"story": "too short"}, "fewer than"), ({"title": " "}, "title"),
                                              ({"resolution_status": "UNKNOWN"}, "SOLVED or UNSOLVED"), ({"sources": "oops"}, "line 1")])
def test_a_submission_that_fails_a_check_creates_nothing(db_session, launched, change, message):
    before = db_session.query(Case).filter_by(origin="autopilot2").count()
    with pytest.raises(Autopilot2Error, match=message):
        asyncio.run(Autopilot2(db_session, Facts()).submit(sub(**change)))
    assert db_session.query(Case).filter_by(origin="autopilot2").count() == before


def test_the_check_reports_discouraged_words_without_changing_the_story(db_session):
    text = TEXT + "\n\nThe report spoke of a rape."
    checked = Autopilot2(db_session).check(sub(story=text))
    assert "rape" in checked["story"]["discouraged_words"]


def test_a_story_that_cannot_get_its_facts_archives_the_case(db_session, launched, made):
    title = f"Murder of Frances {uuid.uuid4().hex[:6]}"
    with pytest.raises(GenerationError):
        asyncio.run(Autopilot2(db_session, Facts(fail=True)).submit(sub(title=title)))
    case = db_session.query(Case).filter_by(canonical_title=title).one()
    made.append(case.id)
    assert case.archived_at is not None and owner_story_of(db_session, case.id) is None and db_session.query(AutopilotRun).filter_by(case_id=case.id).count() == 0


def test_only_autopilot2_cases_are_listed_viewed_and_started(db_session, client, launched, made):
    mine = asyncio.run(Autopilot2(db_session, Facts()).submit(sub(start=False)))
    made.append(mine["case_id"])
    other = Case(canonical_title=f"Plain {uuid.uuid4().hex[:6]}", slug=f"plain-{uuid.uuid4().hex[:8]}", language="en", origin="manual")
    db_session.add(other)
    db_session.commit()
    made.append(other.id)
    ids = [c["case"]["id"] for c in client.get("/api/autopilot2/cases").json()["cases"]]
    assert mine["case_id"] in ids and other.id not in ids
    assert client.get(f"/api/autopilot2/cases/{other.id}").status_code == 404 and client.post(f"/api/autopilot2/cases/{other.id}/start").status_code == 404
    assert client.post(f"/api/autopilot2/cases/{mine['case_id']}/start").status_code == 201
    assert Autopilot2(db_session).blockers(db_session.get(Case, other.id))[0].startswith("This case was not made")


class RecordingPorts(R.Ports):
    def __init__(self):
        self.calls = []

    async def authorize(self):
        self.calls.append("authorize")

    async def research(self, db, case, check_cancel):
        self.calls.append("research")
        db.add(Fact(case_id=case.id, claim="A fact."))
        db.commit()

    async def write_story(self, db, case):
        self.calls.append("write_story")
        return {"outcome": {"language": "en", "status": "done"}}


def one_pass(db_session, case, monkeypatch):
    monkeypatch.setattr("app.documentary.jobs.launch", lambda job_id: None)
    monkeypatch.setattr("app.services.english_hold.holding", lambda db: False)
    ports = RecordingPorts()
    run = AutopilotRun(case_id=case.id, languages_json=json.dumps(["en"]), steps_json=json.dumps(R.S.initial_steps()))
    db_session.add(run)
    db_session.commit()
    asyncio.run(R.AutopilotRunner(ports=ports).advance(db_session, run))
    return ports.calls


def test_swedish_is_a_language_of_autopilot2_only_and_never_of_the_main_autopilot():
    assert Autopilot2.languages() == [*SV.default_languages(), "sv"]
    assert "sv" not in SV.default_languages() and "sv" not in ai_config.autopilot_settings().languages
    assert "sv" in ai_config.multilingual.producible_languages and "sv" not in ai_config.multilingual.production_languages


def test_the_run_of_an_autopilot2_case_does_no_research_and_writes_no_story_but_opens_the_english_film(db_session, launched, made, monkeypatch):
    out = asyncio.run(Autopilot2(db_session, Facts()).submit(sub(start=False)))
    made.append(out["case_id"])
    calls = one_pass(db_session, db_session.get(Case, out["case_id"]), monkeypatch)
    assert "research" not in calls and "write_story" not in calls
    assert db_session.query(DocumentaryJob).filter_by(case_id=out["case_id"]).count() == 1


def test_the_main_autopilot_still_researches_and_writes_the_story_of_its_own_cases(db_session, made, monkeypatch):
    case = Case(canonical_title="Main autopilot regression", slug=f"main-ap-{uuid.uuid4().hex[:8]}", language="en", origin="manual")
    db_session.add(case)
    db_session.commit()
    made.append(case.id)
    calls = one_pass(db_session, case, monkeypatch)
    assert "research" in calls and "write_story" in calls


def test_adopting_an_owner_story_case_changes_only_its_origin_and_starts_nothing(db_session, client, launched, made):
    out = asyncio.run(Autopilot2(db_session, Facts()).submit(sub(start=False)))
    made.append(out["case_id"])
    case = db_session.get(Case, out["case_id"])
    case.origin = "manual"
    db_session.commit()
    sources_before = db_session.query(Source).filter_by(case_id=case.id).count()
    reply = client.post(f"/api/autopilot2/cases/{case.id}/adopt")
    assert reply.status_code == 200 and reply.json()["phases"][0]["status"] == "done"
    db_session.refresh(case)
    assert case.origin == "autopilot2" and launched == [] and db_session.query(AutopilotRun).filter_by(case_id=case.id).count() == 0
    assert db_session.query(Source).filter_by(case_id=case.id).count() == sources_before


def test_a_case_without_an_owner_story_cannot_be_adopted(db_session, client, made):
    other = Case(canonical_title=f"Plain {uuid.uuid4().hex[:6]}", slug=f"plain-{uuid.uuid4().hex[:8]}", language="en", origin="manual")
    db_session.add(other)
    db_session.commit()
    made.append(other.id)
    assert client.post(f"/api/autopilot2/cases/{other.id}/adopt").status_code == 409
    assert client.post("/api/autopilot2/cases/99999999/adopt").status_code == 404
