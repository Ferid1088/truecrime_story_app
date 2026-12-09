import asyncio
import json

import pytest
from conftest import _delete_case_tree
from factories import make_story_version

from app.autopilot import runner as R
from app.autopilot import state as S
from app.core.ai_config import ai_config
from app.db.base import SessionLocal
from app.db.models import (
    AutopilotRun,
    Case,
    CaseTitleCandidate,
    DocumentaryJob,
    Fact,
    MvpFilmReview,
    PublishRequest,
    ShortProductionJob,
    Video,
)
from app.services.budget import BudgetService
from app.utils import utc_now

LANGS = ["en", "de"]


class FakePorts(R.Ports):
    def __init__(self, approve=LANGS, titles=7):
        self.calls: list[str] = []
        self.approve, self.titles = approve, titles

    async def authorize(self):
        self.calls.append("authorize")

    async def research(self, db, case, check_cancel):
        self.calls.append("research")
        db.add(Fact(case_id=case.id, claim="A fact."))
        db.commit()

    async def write_texts(self, db, case, languages):
        self.calls.append("texts")
        for lang in self.approve:
            make_story_version(db, case, kind="final", language=lang, approved_at=utc_now(),
                               approved_by="automatic")
        return {"languages": [{"language": lang, "status": "done"} for lang in self.approve]}

    async def write_titles(self, db, case, languages, selected):
        self.calls.append(f"titles:{','.join(languages)}")
        for lang in languages:
            for n in range(self.titles):
                db.add(CaseTitleCandidate(case_id=case.id, language=lang, title=f"{lang} {n}",
                                          title_norm=f"{lang}{n}-{case.id}"))
        db.commit()


@pytest.fixture(autouse=True)
def own_story_path(monkeypatch):
    """These tests are about the path where every language writes its own story from the English final (config audiodrama.film_adaptation.enabled false, the explicit switch). The adapted path has its own
    tests in test_autopilot_adapted.py."""
    from app.core.ai_config import ai_config

    monkeypatch.setattr(ai_config.audiodrama_settings().film_adaptation, "enabled", False)


@pytest.fixture(autouse=True)
def english_first(monkeypatch):
    """Most tests here are about the rule that English is made and approved before the other languages; the rule has its own switch."""
    monkeypatch.setattr(ai_config.mvp().review, "require_english_first", True)


@pytest.fixture(autouse=True)
def source_texts_pass_the_rule(monkeypatch):
    """The other languages start when every text of the source language passed the owner's rule (and his review). These tests run English and German, so English is the source language here; its texts
    have passed, unless a test says otherwise."""
    from app.shortform import pack as PK

    monkeypatch.setattr(ai_config.creative_pack, "source_language", "en")
    monkeypatch.setattr(PK, "settled_source", lambda db, c: {})


@pytest.fixture
def case(db_session, monkeypatch):
    monkeypatch.setattr("app.documentary.jobs.launch", lambda job_id: None)
    for stale in db_session.query(Case).filter_by(slug="autopilot-runner-test").all():
        _delete_case_tree(db_session, stale.id)
    c = Case(canonical_title="Autopilot runner", slug="autopilot-runner-test", language="en")
    db_session.add(c)
    db_session.commit()
    yield c
    db_session.expire_all()
    _delete_case_tree(db_session, c.id)


@pytest.fixture
def run(db_session, case):
    row = AutopilotRun(case_id=case.id, languages_json=json.dumps(LANGS),
                       steps_json=json.dumps(S.initial_steps()))
    db_session.add(row)
    db_session.commit()
    return row


def runner(db_session, ports):
    # The texts background task (app/autopilot/runner.py's _write_texts) needs its own
    # session: it rolls that session back when done, and rolling db_session itself back
    # would detach objects the rest of the test still holds. SessionLocal makes real,
    # independently-committing sessions against the same test database, so writes the
    # background task commits are visible to db_session once it is refreshed/expired.
    return R.AutopilotRunner(session_factory=SessionLocal, ports=ports)


def passes(db_session, run, ports, n=1):
    """n advances on ONE loop: the texts task the runner spawns keeps running between passes,
    the way it does on the worker's long-lived loop."""
    r = runner(db_session, ports)

    async def drive():
        for _ in range(n):
            await r.advance(db_session, run)

    asyncio.run(drive())
    db_session.refresh(run)


def approve_english(db_session, run, lang="en"):
    """The English film finished and the owner approved its render: the point where the other languages start."""
    job = db_session.get(DocumentaryJob, S.film_job_ids(run)[lang])
    job.status = "completed"
    db_session.add(MvpFilmReview(case_id=run.case_id, language=lang, state="APPROVED"))
    db_session.commit()


def finish_films(db_session, run, status="completed"):
    for job_id in S.film_job_ids(run).values():
        db_session.get(DocumentaryJob, job_id).status = status
    db_session.commit()


def test_research_runs_only_when_the_case_has_no_facts(db_session, run):
    ports = FakePorts()
    passes(db_session, run, ports)
    assert ports.calls[:2] == ["authorize", "research"]
    assert S.step_status(run, "research") == "done"
    passes(db_session, run, ports)
    assert ports.calls.count("research") == 1


def test_one_film_job_per_language_is_made_from_the_approved_final_with_the_configured_profile(
        db_session, run, case):
    ports = FakePorts()
    passes(db_session, run, ports)
    assert set(S.film_job_ids(run)) == {"en"}  # de waits for en's visual searches
    approve_english(db_session, run)
    passes(db_session, run, ports)
    ids = S.film_job_ids(run)
    assert set(ids) == set(LANGS)
    for lang, job_id in ids.items():
        job = db_session.get(DocumentaryJob, job_id)
        assert json.loads(job.languages_json) == [lang]
        assert job.mode == "full"
        assert job.render_profile == ai_config.autopilot_settings().render_profile
        assert job.master_version_id is not None and not job.from_zero
    passes(db_session, run, ports)
    assert S.film_job_ids(run) == ids
    assert db_session.query(DocumentaryJob).filter_by(case_id=case.id).count() == 2


def test_a_language_whose_text_is_not_approved_is_listed_and_the_others_still_get_a_film(
        db_session, run):
    ports = FakePorts(approve=["en"])
    passes(db_session, run, ports)
    approve_english(db_session, run)
    passes(db_session, run, ports)
    assert set(S.film_job_ids(run)) == {"en"}
    need = next(n for n in S.needs(run) if n["kind"] == "text_not_approved")
    assert need["language"] == "de" and need["blocking"] is True
    assert run.status == "waiting_owner"


def test_a_stopped_film_is_listed_with_its_reason_and_clears_when_the_job_is_resumed(
        db_session, run):
    ports = FakePorts()
    passes(db_session, run, ports)
    approve_english(db_session, run)
    passes(db_session, run, ports)
    job = db_session.get(DocumentaryJob, S.film_job_ids(run)["de"])
    job.status, job.error = "failed", "the narrator voice was refused"
    db_session.commit()
    passes(db_session, run, ports)
    need = next(n for n in S.needs(run) if n["kind"] == "film_stopped")
    assert need["language"] == "de" and "narrator voice was refused" in need["message"]
    assert run.status == "waiting_owner"
    job.status, job.error = "queued", None
    db_session.commit()
    passes(db_session, run, ports)
    assert not any(n["kind"] == "film_stopped" for n in S.needs(run))
    assert run.status == "running"


def test_the_source_language_titles_come_first_and_the_other_languages_wait_until_every_source_text_passed_the_owners_rule(db_session, run, case, monkeypatch):
    from app.shortform import pack as PK

    monkeypatch.setattr(PK, "settled_source", lambda db, c: None)
    ports = FakePorts(titles=ai_config.case_naming.candidates_per_language)
    passes(db_session, run, ports)
    approve_english(db_session, run)
    passes(db_session, run, ports)
    finish_films(db_session, run)
    passes(db_session, run, ports)
    assert "titles:en" in ports.calls and not any(call.startswith("titles:") and "de" in call for call in ports.calls)
    assert not any(n["kind"] == "texts_release" for n in S.needs(run))                       # no release is asked of the owner
    monkeypatch.setattr(PK, "settled_source", lambda db, c: {})
    passes(db_session, run, ports)
    assert "titles:de" in ports.calls


def test_title_candidates_that_already_exist_do_not_finish_the_titles_before_the_pack_and_the_source_texts_passed_the_rule(db_session, run, case, monkeypatch):
    """Case 442: the naming step had made the candidates of all languages, so the titles step looked done and the creative pack (Short titles, cover texts) was never made."""
    from app.shortform import pack as PK

    monkeypatch.setattr(PK, "settled_source", lambda db, c: None)
    target = ai_config.case_naming.candidates_per_language
    for lang in ("en", "de"):
        for n in range(target):
            db_session.add(CaseTitleCandidate(case_id=case.id, language=lang, title=f"{lang} early {n}", title_norm=f"{lang}early{n}-{case.id}"))
    db_session.commit()
    ports = FakePorts(titles=0)
    passes(db_session, run, ports)
    approve_english(db_session, run)
    passes(db_session, run, ports)
    finish_films(db_session, run)
    passes(db_session, run, ports)
    assert "titles:en" in ports.calls and not any(call.startswith("titles:") and "de" in call for call in ports.calls)          # the pack of English is asked for, German waits
    assert S.step_status(run, "titles") != "done"
    monkeypatch.setattr(PK, "settled_source", lambda db, c: {})
    passes(db_session, run, ports, n=2)
    assert "titles:de" in ports.calls and S.step_status(run, "titles") == "done"


def test_titles_are_made_for_languages_that_lack_their_candidates_and_never_confirmed(
        db_session, run, case):
    short_by_one = ai_config.case_naming.candidates_per_language - 1
    ports = FakePorts(titles=short_by_one)
    passes(db_session, run, ports)
    approve_english(db_session, run)
    passes(db_session, run, ports)
    finish_films(db_session, run)
    passes(db_session, run, ports)
    assert "titles:en,de" in ports.calls
    need = next(n for n in S.needs(run) if n["kind"] == "titles_short")
    assert f"{short_by_one} of {ai_config.case_naming.candidates_per_language}" in need["message"]
    assert db_session.query(CaseTitleCandidate).filter_by(
        case_id=case.id, status="selected").count() == 0
    assert S.step_status(run, "titles") == "waiting"


def test_a_failed_shorts_item_blocks_and_a_skipped_one_only_informs(db_session, run, case):
    ports = FakePorts()
    passes(db_session, run, ports)
    approve_english(db_session, run)
    passes(db_session, run, ports)
    finish_films(db_session, run)
    job_id = S.film_job_ids(run)["en"]
    passes(db_session, run, ports)
    db_session.add_all([
        ShortProductionJob(unique_key=f"t-{job_id}-a", case_id=case.id, film_job_id=job_id,
                           language="en", stage="script_render", status="failed",
                           error="no render"),
        ShortProductionJob(unique_key=f"t-{job_id}-b", case_id=case.id, film_job_id=job_id,
                           language="en", stage="script_render", status="skipped",
                           error="audit")])
    db_session.commit()
    passes(db_session, run, ports)
    kinds = {n["kind"]: n["blocking"] for n in S.needs(run)}
    assert kinds["short_failed"] is True and kinds["short_skipped"] is False


def test_the_run_completes_with_a_dry_run_queue_and_sends_nothing(db_session, run, case):
    ports = FakePorts()
    passes(db_session, run, ports)
    approve_english(db_session, run)
    passes(db_session, run, ports)
    finish_films(db_session, run)
    for lang, job_id in S.film_job_ids(run).items():
        db_session.add(Video(case_id=case.id, job_id=job_id, language=lang, state="rendered",
                             file_path=f"data/{lang}.mp4"))
    db_session.commit()
    passes(db_session, run, ports)
    for row in db_session.query(ShortProductionJob).filter_by(case_id=case.id):
        row.status = "done"
    db_session.commit()
    passes(db_session, run, ports)
    assert run.status == "completed" and run.completed_at is not None
    assert S.step_status(run, "publish") == "done"
    rows = db_session.query(PublishRequest).filter_by(run_id=run.id).all()
    assert {r.kind for r in rows} == {"film"} and {r.language for r in rows} == set(LANGS)
    assert all(r.status == "dry_run" and json.loads(r.request_json)["sent"] is False
               for r in rows)
    assert {json.loads(r.request_json)["title"] for r in rows} == {"en 0", "de 0"}
    assert any(n["kind"] == "confirm_titles" and not n["blocking"] for n in S.needs(run))


@pytest.fixture
def host_on(monkeypatch):
    monkeypatch.setattr(ai_config.avatar, "enabled", True)
    monkeypatch.setattr(ai_config.host, "enabled", True)


def test_a_film_with_no_approved_avatar_is_kept_out_of_the_publish_queue(db_session, run, case, host_on):
    """A3: the autopilot never queues a film for publish without an approved avatar look for
    its language; it only ever asks the owner to approve one, and the other language is
    unaffected."""
    import json as J

    from factories import make_story_version

    from app.db.models import ProductionScript

    ports = FakePorts()
    passes(db_session, run, ports)
    approve_english(db_session, run)
    passes(db_session, run, ports)
    finish_films(db_session, run)
    sv = make_story_version(db_session, case, language="en")
    draft = ProductionScript(case_id=case.id, story_version_id=sv.id, language="en", mode="full",
                             status="composed", duration_seconds=600.0,
                             script_json=J.dumps({"avatar_used": False}))
    db_session.add(draft)
    # the en film passes the O2 outfit gate; the avatar gate is what fires
    from app.documentary import outfits as OF
    OF.select_outfit(db_session, OF.create_outfit(db_session, case.id, "en", "Navy",
                                                outfit_ref="en/blazerJeans"))
    db_session.commit()
    for lang, job_id in S.film_job_ids(run).items():
        db_session.add(Video(case_id=case.id, job_id=job_id, language=lang, state="rendered",
                             file_path=f"data/{lang}.mp4",
                             production_script_id=draft.id if lang == "en" else None))
    db_session.commit()
    passes(db_session, run, ports)
    for row in db_session.query(ShortProductionJob).filter_by(case_id=case.id):
        row.status = "done"
    db_session.commit()
    passes(db_session, run, ports)
    rows = db_session.query(PublishRequest).filter_by(run_id=run.id).all()
    assert {r.language for r in rows if r.kind == "film"} == {"de"}
    need = next(n for n in S.needs(run) if n["kind"] == "approve_avatar")
    assert need["language"] == "en" and need["blocking"] is True


def test_a_film_without_a_chosen_outfit_asks_for_one_and_is_kept_out(db_session, run, case, host_on, monkeypatch):
    """O2: the final version needs an outfit chosen for its language — a film whose language
    has none is kept out of the publish queue and gets a 'choose outfit' need; the other
    language is unaffected."""
    import json as J

    from factories import make_story_version

    from app.db.models import ProductionScript
    from app.documentary import outfits as OF

    monkeypatch.setattr(OF, "choose_random", lambda db, case_id, language: None)       # the library has no outfit to pick
    ports = FakePorts()
    passes(db_session, run, ports)
    approve_english(db_session, run)
    passes(db_session, run, ports)
    finish_films(db_session, run)
    sv = make_story_version(db_session, case, language="en")
    draft = ProductionScript(case_id=case.id, story_version_id=sv.id, language="en", mode="full",
                             status="composed", duration_seconds=600.0,
                             script_json=J.dumps({"avatar_used": True}))
    db_session.add(draft)
    # de gets a real chosen outfit; en keeps none
    OF.select_outfit(db_session, OF.create_outfit(db_session, case.id, "de", "Navy",
                                                outfit_ref="de/blazerJeans"))
    db_session.commit()
    for lang, job_id in S.film_job_ids(run).items():
        db_session.add(Video(case_id=case.id, job_id=job_id, language=lang, state="rendered",
                             file_path=f"data/{lang}.mp4",
                             production_script_id=draft.id if lang == "en" else None))
    db_session.commit()
    passes(db_session, run, ports)
    for row in db_session.query(ShortProductionJob).filter_by(case_id=case.id):
        row.status = "done"
    db_session.commit()
    passes(db_session, run, ports)
    need = next(n for n in S.needs(run) if n["kind"] == "choose_outfit")
    assert need["language"] == "en" and need["blocking"] is True
    assert "choose outfit" in need["message"]
    # the de film (no production script → no host gate) is not blocked by the en outfit need
    rows = db_session.query(PublishRequest).filter_by(run_id=run.id).all()
    assert "de" in {r.language for r in rows if r.kind == "film"}
    assert not any(n["language"] == "de" and n["kind"] == "choose_outfit"
                   for n in S.needs(run))


def test_a_film_with_a_youtube_clip_pending_review_is_queued_without_asking_the_owner(db_session, run, case, monkeypatch):
    """Owner decision 2026-11-25: the YouTube clips of a film need no review of the owner, now or later."""
    monkeypatch.setattr(ai_config.avatar, "enabled", False)
    import json as J

    from factories import make_story_version

    from app.db.models import ProductionScript, VisualAsset
    from app.documentary import outfits as OF

    ports = FakePorts()
    passes(db_session, run, ports)
    approve_english(db_session, run)
    passes(db_session, run, ports)
    finish_films(db_session, run)
    sv = make_story_version(db_session, case, language="en")
    db_session.add(VisualAsset(
        case_id=case.id, asset_code="VIS_YT1", asset_type="video", provider="youtube_clip",
        rights_status="editorial_review_required", verification_status="verified",
        local_path="data/x.mp4"))
    script = J.dumps({"avatar_used": True,
                      "shots": [{"asset_id": "VIS_YT1", "kind": "video"}]})
    draft = ProductionScript(case_id=case.id, story_version_id=sv.id, language="en", mode="full",
                             status="composed", duration_seconds=600.0, script_json=script)
    db_session.add(draft)
    OF.select_outfit(db_session, OF.create_outfit(db_session, case.id, "en", "Navy",
                                                outfit_ref="en/blazerJeans"))
    db_session.commit()
    for lang, job_id in S.film_job_ids(run).items():
        db_session.add(Video(case_id=case.id, job_id=job_id, language=lang, state="rendered",
                             file_path=f"data/{lang}.mp4",
                             production_script_id=draft.id if lang == "en" else None))
    db_session.commit()
    passes(db_session, run, ports)
    for row in db_session.query(ShortProductionJob).filter_by(case_id=case.id):
        row.status = "done"
    db_session.commit()
    passes(db_session, run, ports)
    assert not any(n["kind"] == "review_youtube_clips" for n in S.needs(run))
    rows = db_session.query(PublishRequest).filter_by(run_id=run.id).all()
    assert "en" in {r.language for r in rows if r.kind == "film"}


def test_the_case_budget_stops_the_run_before_any_paid_call(db_session, run, case):
    BudgetService(db_session).record(case_id=case.id, stage="spent", model=None, units=1,
                                     cost_eur=ai_config.budget.total_cap_eur + 1)
    ports = FakePorts()
    passes(db_session, run, ports)
    need = next(n for n in S.needs(run) if n["kind"] == "budget")
    assert "budget" in need["message"] and run.status == "waiting_owner"
    assert ports.calls == []


def test_a_cancelled_run_stops_without_doing_more_work(db_session, run):
    run.status = "cancelled"
    db_session.commit()
    ports = FakePorts()
    asyncio.run(R.AutopilotRunner(ports=ports).run(run.id))
    assert ports.calls == []


def test_a_failed_research_is_listed_with_its_reason(db_session, run):
    class Boom(FakePorts):
        async def research(self, db, case, check_cancel):
            raise ValueError("search layer exploded")

    passes(db_session, run, Boom())
    need = next(n for n in S.needs(run) if n["kind"] == "research_failed")
    assert "search layer exploded" in need["message"] and run.status == "waiting_owner"


def test_a_language_left_unapproved_is_not_paid_for_again_on_every_pass(db_session, run):
    ports = FakePorts(approve=["en"])
    passes(db_session, run, ports)
    approve_english(db_session, run)
    passes(db_session, run, ports, n=4)
    assert ports.calls.count("texts") == 2          # English alone, then once for all the languages
    need = next(n for n in S.needs(run) if n["kind"] == "text_not_approved")
    assert need["language"] == "de" and run.status == "waiting_owner"


def test_the_reason_a_text_is_not_approved_names_its_open_issue(db_session, run, case):
    ports = FakePorts(approve=["en"])
    notes = {"checks": {"open_issues": [{"severity": "high", "kind": "wrong_detail",
                                         "problem": "The ending states a date as certain."}]}}
    make_story_version(db_session, case, kind="final", language="de", status="open_issues",
                       critic_notes=json.dumps(notes))
    passes(db_session, run, ports)
    approve_english(db_session, run)
    passes(db_session, run, ports)
    need = next(n for n in S.needs(run) if n["kind"] == "text_not_approved")
    assert "The ending states a date as certain." in need["message"]


def test_a_failing_provider_call_is_tried_the_configured_number_of_times_then_left(
        db_session, run):
    class Boom(FakePorts):
        async def research(self, db, case, check_cancel):
            self.calls.append("research")
            raise ValueError("search layer exploded")

    ports = Boom()
    limit = ai_config.autopilot_settings().max_attempts_per_phase
    passes(db_session, run, ports, n=limit + 3)
    assert ports.calls.count("research") == limit
    assert any("exploded" in n["message"] for n in S.needs(run))


def test_a_phase_that_waits_for_the_owner_is_shown_as_waiting(db_session, run):
    ports = FakePorts(approve=["en"])
    passes(db_session, run, ports)
    approve_english(db_session, run)
    passes(db_session, run, ports)
    assert S.step_status(run, "texts") == "waiting"


def test_a_text_the_owner_gets_approved_lets_the_autopilot_go_on_to_the_film_and_then_the_other_languages(
        db_session, run, case):
    ports = FakePorts(approve=[])
    passes(db_session, run, ports, n=2)
    assert ports.calls.count("texts") == 1 and not S.film_job_ids(run)
    make_story_version(db_session, case, kind="final", language="en", approved_at=utc_now(),
                       approved_by="owner")
    passes(db_session, run, ports)
    assert set(S.film_job_ids(run)) == {"en"}
    approve_english(db_session, run)
    passes(db_session, run, ports)
    assert ports.calls.count("texts") == 3             # one as soon as English was approved (the stories of every other language are written then), one more when all the languages join the run


def test_no_finished_long_film_needs_an_owner_review(db_session, run):
    assert ai_config.autopilot_settings().owner_approval_languages == []
    ports = FakePorts()
    passes(db_session, run, ports)
    db_session.get(DocumentaryJob, S.film_job_ids(run)["en"]).status = "completed"
    db_session.commit()
    passes(db_session, run, ports)
    assert not any(n["kind"] == "film_review" and n["language"] == "en" for n in S.needs(run))
    assert (S.step_detail(run, "films") or "").startswith("1 of 1 films finished")


def test_the_other_languages_start_only_after_the_english_film_is_finished_and_approved(db_session, run, monkeypatch):
    monkeypatch.setattr(ai_config.autopilot_settings(), "owner_approval_languages", ["en", "de"])       # the switch for an owner who wants to review the English film
    ports = FakePorts()
    passes(db_session, run, ports)
    assert set(S.film_job_ids(run)) == {"en"}
    db_session.get(DocumentaryJob, S.film_job_ids(run)["en"]).status = "completed"
    db_session.commit()
    passes(db_session, run, ports)
    need = next(n for n in S.needs(run) if n["kind"] == "film_review")
    assert need["language"] == "en" and need["blocking"] is True
    assert set(S.film_job_ids(run)) == {"en"}               # finished but not approved: nobody else starts
    db_session.add(MvpFilmReview(case_id=run.case_id, language="en", state="APPROVED"))
    db_session.commit()
    passes(db_session, run, ports)
    assert set(S.film_job_ids(run)) == set(LANGS)


def test_a_stopped_english_film_holds_the_other_languages_and_is_listed(db_session, run):
    ports = FakePorts()
    passes(db_session, run, ports)
    en = db_session.get(DocumentaryJob, S.film_job_ids(run)["en"])
    en.status, en.error = "failed", "render exploded"
    db_session.commit()
    passes(db_session, run, ports)
    assert set(S.film_job_ids(run)) == {"en"}
    need = next(n for n in S.needs(run) if n["kind"] == "film_stopped")
    assert need["language"] == "en"


def test_a_failed_english_text_starts_no_film_and_is_listed(db_session, run):
    ports = FakePorts(approve=["de"])
    passes(db_session, run, ports)
    assert set(S.film_job_ids(run)) == set()
    need = next(n for n in S.needs(run) if n["kind"] == "text_not_approved")
    assert need["language"] == "en"


def test_only_the_english_text_is_written_until_the_english_film_is_approved(db_session, run, case):
    seen = []

    class Recording(FakePorts):
        async def write_texts(self, db, case, languages):
            seen.append(list(languages))
            return await super().write_texts(db, case, languages)

    ports = Recording()
    passes(db_session, run, ports)
    assert seen == [["en"]] and set(S.film_job_ids(run)) == {"en"}
    approve_english(db_session, run)
    passes(db_session, run, ports)
    assert set(S.film_job_ids(run)) == set(LANGS)


def test_without_the_english_first_rule_no_language_waits_for_the_english_film_to_be_approved(db_session, run, monkeypatch):
    monkeypatch.setattr(ai_config.mvp().review, "require_english_first", False)
    seen = []

    class Recording(FakePorts):
        async def write_texts(self, db, case, languages):
            seen.append(list(languages))
            return await super().write_texts(db, case, languages)

    ports = Recording()
    passes(db_session, run, ports)
    assert seen == [LANGS], "the texts of every language are written at once, no language waits for the English film's approval"
    assert set(S.film_job_ids(run)) == set(LANGS), "a language's film starts the moment its own final text is approved: nothing waits for the English film's searches"
    assert "before you approve the case's pictures and videos" in S.step_detail(run, "films")


def test_a_film_that_waits_for_the_visual_approval_goes_on_by_itself_when_the_owner_approves(db_session, run, monkeypatch):
    monkeypatch.setattr(ai_config.mvp().review, "require_english_first", False)
    from app.documentary import jobs as J
    from app.documentary.mvp import visual_gate as VG

    ports = FakePorts()
    passes(db_session, run, ports)
    job = db_session.get(DocumentaryJob, S.film_job_ids(run)["de"])
    job.status, job.error = "failed", f"Awaiting picture review: the de film waits for {VG.WAITING_MARK}. Open Review pictures and approve the package."
    db_session.commit()
    launched = []
    monkeypatch.setattr(J, "launch", launched.append)
    monkeypatch.setattr(VG, "status", lambda db, case_id: {"open": False, "state": "awaiting_owner", "reason": "x"})
    passes(db_session, run, ports)
    assert launched == [] and any(n["kind"] == "visual_approval" for n in S.needs(run)), "closed gate: one clear owner task, nothing resumed, no per-language 'film stopped'"
    assert not any(n["kind"] == "film_stopped" and n["language"] == "de" for n in S.needs(run))
    monkeypatch.setattr(VG, "status", lambda db, case_id: {"open": True, "state": "approved"})
    passes(db_session, run, ports)
    assert launched == [job.id]
    db_session.refresh(job)
    assert job.status == "queued" and job.error is None


def test_an_unrelated_failed_film_is_not_resumed_by_the_visual_approval(db_session, run, monkeypatch):
    monkeypatch.setattr(ai_config.mvp().review, "require_english_first", False)
    from app.documentary import jobs as J
    from app.documentary.mvp import visual_gate as VG

    ports = FakePorts()
    passes(db_session, run, ports)
    job = db_session.get(DocumentaryJob, S.film_job_ids(run)["de"])
    job.status, job.error = "failed", "The voice provider refused the text."
    db_session.commit()
    launched = []
    monkeypatch.setattr(J, "launch", launched.append)
    monkeypatch.setattr(VG, "status", lambda db, case_id: {"open": True, "state": "approved"})
    passes(db_session, run, ports)
    assert launched == [] and any(n["kind"] == "film_stopped" and n["language"] == "de" for n in S.needs(run))


def test_a_failed_texts_write_is_retried_up_to_the_limit_then_listed(db_session, run):
    class Boom(FakePorts):
        async def write_texts(self, db, case, languages):
            self.calls.append("texts")
            raise ValueError("gateway exploded")

    ports = Boom()
    limit = ai_config.autopilot_settings().max_attempts_per_phase
    passes(db_session, run, ports, n=limit + 3)
    assert ports.calls.count("texts") == limit
    need = next(n for n in S.needs(run) if n["kind"] == "texts_failed")
    assert "gateway exploded" in need["message"]


def test_every_chosen_language_starts_together_after_english_and_a_review_holds_none_of_them(db_session, case, monkeypatch):
    monkeypatch.setattr(ai_config.autopilot_settings(), "owner_approval_languages", ["tr"])       # the switch for an owner who wants to review the Persian film
    chosen = ["en", "de", "tr"]                     # ar, es, it, fr, pt, tr were skipped by the owner
    row = AutopilotRun(case_id=case.id, languages_json=json.dumps(chosen), steps_json=json.dumps(S.initial_steps()))
    db_session.add(row)
    db_session.commit()
    ports = FakePorts(approve=chosen)
    passes(db_session, row, ports)
    assert set(S.film_job_ids(row)) == {"en"}
    approve_english(db_session, row)
    passes(db_session, row, ports)
    ids = S.film_job_ids(row)
    assert set(ids) == set(chosen)                  # both others start in the same pass; the skipped ones never exist
    assert db_session.query(DocumentaryJob).filter_by(case_id=case.id).count() == 3
    for lang in ("de", "tr"):
        db_session.get(DocumentaryJob, ids[lang]).status = "completed"
    db_session.commit()
    passes(db_session, row, ports)
    need = next(n for n in S.needs(row) if n["kind"] == "film_review")
    assert need["language"] == "tr" and need["blocking"] is True and "go on without waiting" in need["message"]
    assert "3 of 3" not in (S.step_detail(row, "films") or "") and "2 of 3 films finished" in (S.step_detail(row, "films") or "")
    assert db_session.get(DocumentaryJob, ids["de"]).status == "completed"      # the review of tr touched nothing else
    db_session.add(MvpFilmReview(case_id=case.id, language="tr", state="APPROVED"))
    db_session.commit()
    passes(db_session, row, ports)
    assert not any(n["kind"] == "film_review" for n in S.needs(row))
    assert S.step_status(row, "films") == "done"


def test_a_run_started_with_persian_before_it_was_switched_off_goes_on_without_it(db_session, case):
    row = AutopilotRun(case_id=case.id, languages_json=json.dumps(["en", "de", "fa"]), steps_json=json.dumps(S.initial_steps()))
    db_session.add(row)
    db_session.commit()
    ports = FakePorts(approve=["en", "de"])
    passes(db_session, row, ports)
    approve_english(db_session, row)
    passes(db_session, row, ports)
    assert set(S.film_job_ids(row)) == {"en", "de"} and not any(n.get("language") == "fa" for n in S.needs(row))
    assert json.loads(row.languages_json) == ["en", "de", "fa"], "the saved run keeps what it was started with; only what is produced changes"


def test_a_failed_language_is_isolated_the_others_go_on_and_a_transient_failure_is_retried_by_itself(db_session, case):
    chosen = ["en", "de", "es", "tr"]
    row = AutopilotRun(case_id=case.id, languages_json=json.dumps(chosen), steps_json=json.dumps(S.initial_steps()))
    db_session.add(row)
    db_session.commit()
    ports = FakePorts(approve=chosen)
    passes(db_session, row, ports)
    approve_english(db_session, row)
    passes(db_session, row, ports)
    ids = S.film_job_ids(row)
    de, es, tr = (db_session.get(DocumentaryJob, ids[lang]) for lang in ("de", "es", "tr"))
    de.status, de.error = "failed", "the narrator voice was refused"        # not transient: waits for the owner
    es.status = "running"
    tr.status, tr.error = "failed", "HTTP 503 temporarily unavailable"       # transient: retried without the owner
    db_session.commit()
    passes(db_session, row, ports)
    db_session.refresh(es)
    db_session.refresh(tr)
    stopped = [n for n in S.needs(row) if n["kind"] == "film_stopped"]
    assert [n["language"] for n in stopped] == ["de"]
    assert es.status == "running"                                          # a problem in another language touched nothing here
    assert tr.status == "queued" and tr.error is None and tr.auto_resumes == 1


def test_the_stories_of_all_autopilot_languages_are_written_after_english_not_only_the_saved_film_languages():
    from app.autopilot.runner import story_languages
    from app.autopilot import service as SV

    assert story_languages(["en"]) == ["en", *[lang for lang in SV.default_languages() if lang != "en"]]
    assert story_languages(["de", "en"])[:2] == ["de", "en"] and len(set(story_languages(["de", "en"]))) == len(story_languages(["de", "en"]))


def test_a_run_whose_texts_were_finished_earlier_still_gets_the_other_languages_stories(db_session, run, case):
    ports = FakePorts(approve=["en"])
    passes(db_session, run, ports, n=3)
    before = ports.calls.count("texts")
    S.remember(run, "texts", "other_stories_started", False)
    S.set_step(run, "texts", "done")
    db_session.commit()
    passes(db_session, run, ports, n=2)
    assert ports.calls.count("texts") >= before and S.recall(run, "texts", "other_stories_started", False)


def test_a_film_needs_no_avatar_when_the_avatar_is_switched_off(db_session, run, case, monkeypatch):
    """The avatar is off in the config: no film has a host, so none is kept out of the publish queue for lacking one."""
    import json as J

    from factories import make_story_version

    from app.db.models import ProductionScript

    monkeypatch.setattr(ai_config.avatar, "enabled", False)
    ports = FakePorts()
    passes(db_session, run, ports)
    approve_english(db_session, run)
    passes(db_session, run, ports)
    finish_films(db_session, run)
    sv = make_story_version(db_session, case, language="en")
    draft = ProductionScript(case_id=case.id, story_version_id=sv.id, language="en", mode="full", status="composed", duration_seconds=600.0, script_json=J.dumps({"avatar_used": False}))
    db_session.add(draft)
    db_session.commit()
    for lang, job_id in S.film_job_ids(run).items():
        db_session.add(Video(case_id=case.id, job_id=job_id, language=lang, state="rendered", file_path=f"data/{lang}.mp4", production_script_id=draft.id if lang == "en" else None))
    db_session.commit()
    passes(db_session, run, ports)
    assert not any(n["kind"] in ("approve_avatar", "choose_outfit") for n in S.needs(run))


def test_a_short_that_waits_for_its_voice_approval_is_a_blocking_need_of_the_run(db_session, run, case):
    ports = FakePorts()
    passes(db_session, run, ports)
    approve_english(db_session, run)
    passes(db_session, run, ports)
    finish_films(db_session, run)
    passes(db_session, run, ports)
    rows = db_session.query(ShortProductionJob).filter_by(case_id=case.id).all()
    assert rows
    for row in rows:
        row.status = "awaiting_voice"
        row.language = "en"
    db_session.commit()
    passes(db_session, run, ports)
    need = next(n for n in S.needs(run) if n["kind"] == "approve_short_voices")
    assert need["language"] == "en" and need["blocking"] is True and f"{len(rows)} en Shorts" in need["message"]


def test_a_case_the_owner_archived_shows_no_waiting_task_in_the_monitor(db_session, run, case):
    from app.lifecycle import case_archive
    from app.orchestration.api import _run

    S.add_need(run, "films:de:film_review", "film_review", "Review and approve the de film", language="de")
    db_session.commit()
    assert [n["kind"] for n in _run(db_session, run)["needs_you"]] == ["film_review"]
    case_archive.archive(db_session, case)
    assert _run(db_session, run)["needs_you"] == []
