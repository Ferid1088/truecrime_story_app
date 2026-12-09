"""The order of an adapted film (owner order 2026-12-09): after the English final story only the English spoken text is written; every other language adapts it (config audiodrama.film_adaptation) and writes
no story of its own. A language's film starts when the English spoken text with its turns exists; a failed adaptation stops only that language."""

import json

import pytest
from factories import make_blueprint, make_story_version
from test_autopilot_runner import FakePorts, approve_english, case, passes, runner  # noqa: F401  (fixtures)

from app.autopilot import runner as R
from app.autopilot import state as S
from app.core.ai_config import ai_config
from app.db.models import AutopilotRun, DocumentaryJob, StoryVersion
from app.documentary import jobs as J
from app.utils import utc_now

LANGS = ["en", "de", "ar"]


@pytest.fixture(autouse=True)
def adapted_path(monkeypatch):
    rules = ai_config.audiodrama_settings().film_adaptation
    monkeypatch.setattr(rules, "enabled", True)
    monkeypatch.setattr(rules, "languages", ["de", "ar", "es", "it", "fr", "pt", "tr"])


@pytest.fixture
def run(db_session, case):  # noqa: F811
    row = AutopilotRun(case_id=case.id, languages_json=json.dumps(LANGS), steps_json=json.dumps(S.initial_steps()))
    db_session.add(row)
    db_session.commit()
    return row


def spoken_of(db, case, final, language, bp, with_turns=True):
    structure = {"blueprint_id": bp.id, **({"perspective": {"turns": 3}} if with_turns else {})}
    return make_story_version(db, case, kind="spoken", language=language, master_version_id=final.id, narrative_structure=json.dumps(structure))


def test_no_other_language_writes_a_story_of_its_own_and_the_texts_phase_needs_the_english_final_only(db_session, run):
    ports = FakePorts(approve=["en"])
    passes(db_session, run, ports, n=2)
    assert R.story_languages(LANGS) == ["en"], "an adapted language is never given to the language pipeline"
    assert S.step_status(run, "texts") == "done" and R.approved_final(db_session, run.case_id, "de") is None


def test_an_adapted_language_waits_for_the_english_spoken_text_with_its_turns(db_session, run, case):  # noqa: F811
    ports = FakePorts(approve=["en"])
    passes(db_session, run, ports, n=3)
    assert set(S.film_job_ids(run)) == {"en"}, "the English film starts at once; German and Arabic do not"
    final = R.approved_final(db_session, case.id, "en")
    bp = make_blueprint(db_session, case, story_version=final)
    spoken_of(db_session, case, final, "en", bp, with_turns=False)
    passes(db_session, run, ports)
    assert set(S.film_job_ids(run)) == {"en"}, "an English spoken text without its turns is not the source"
    spoken_of(db_session, case, final, "en", bp)
    passes(db_session, run, ports)
    ids = S.film_job_ids(run)
    assert set(ids) == {"en", "de", "ar"}, "both languages start together the moment the source exists"
    for lang in ("de", "ar"):
        job = db_session.get(DocumentaryJob, ids[lang])
        assert job.master_version_id == final.id and json.loads(job.languages_json) == [lang], "the English final is the master of an adapted language's film"
    assert db_session.query(StoryVersion).filter(StoryVersion.case_id == case.id, StoryVersion.kind == "final", StoryVersion.language.in_(("de", "ar"))).count() == 0


def test_a_failed_adaptation_blocks_only_its_own_language(db_session, run, case):  # noqa: F811
    ports = FakePorts(approve=["en"])
    passes(db_session, run, ports, n=3)
    final = R.approved_final(db_session, case.id, "en")
    bp = make_blueprint(db_session, case, story_version=final)
    spoken_of(db_session, case, final, "en", bp)
    passes(db_session, run, ports)
    ids = S.film_job_ids(run)
    de, ar = (db_session.get(DocumentaryJob, ids[lang]) for lang in ("de", "ar"))
    de.status, de.error = "failed", "de: AdaptationError: the adaptation stayed refused"
    ar.status = "running"
    db_session.commit()
    passes(db_session, run, ports)
    stopped = [n for n in S.needs(run) if n["kind"] == "film_stopped"]
    assert [n["language"] for n in stopped] == ["de"] and db_session.get(DocumentaryJob, ids["ar"]).status == "running"


def test_the_step_says_what_the_adapted_languages_wait_for(db_session, run):
    passes(db_session, run, FakePorts(approve=["en"]), n=3)
    assert "de, ar wait for the en spoken text they are adapted from" in (S.step_detail(run, "films") or "")


def test_a_job_of_an_adapted_language_is_made_from_the_english_final_and_a_language_that_is_not_adapted_may_not_borrow_it(db_session, case, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ai_config.audiodrama_settings().film_adaptation, "languages", ["de"])
    final = make_story_version(db_session, case, kind="final", language="en", approved_at=utc_now(), approved_by="automatic")
    assert J.create_job(db_session, case, final, ["de"], "full", None, "publish").master_version_id == final.id
    with pytest.raises(ValueError, match="in the job's language"):
        J.create_job(db_session, case, final, ["fr"], "full", None, "publish")


def test_the_explicit_switch_gives_back_the_own_story_of_every_language(monkeypatch):
    monkeypatch.setattr(ai_config.audiodrama_settings().film_adaptation, "enabled", False)
    assert R.story_languages(["en", "de"])[:2] == ["en", "de"] and not R.is_adapted("de")
