"""Owner decision 2026-11-26: the voice of a Persian Short is approved by the owner before the Short is filmed (the language is set in `short_form.production.voice_approval_languages`)."""

import json
from pathlib import Path

from test_shorts_production import _fake_export, _job, _voiced_without_a_provider  # noqa: F401  (the autouse fixture that stands in for the paid voice)

from app.shortform import pipeline
from app.shortform import voice_approval as VA
from app.shortform.agents import MockShortsTextAdapter


def _setup(monkeypatch, tmp_path, languages):
    monkeypatch.setattr(pipeline.ai_config.short_form.production, "voice_approval_languages", languages)
    monkeypatch.setattr(pipeline.ai_config.documentary, "storage_dir", str(tmp_path / "cases"))
    monkeypatch.setattr(pipeline.storage, "rel", lambda path: str(Path(path).resolve().relative_to(tmp_path)))
    monkeypatch.setattr(pipeline.storage, "resolve", lambda path: tmp_path / path if path else None)
    monkeypatch.setattr(pipeline, "build_export_package", _fake_export)


def test_a_short_of_an_approval_language_waits_with_its_voice_and_is_not_filmed(db_session, tmp_path, monkeypatch):
    job = _job(db_session, tmp_path)
    _setup(monkeypatch, tmp_path, ["de"])
    pipeline.produce_for_job(db_session, job)
    waiting = db_session.query(pipeline.ShortProductionJob).filter_by(film_job_id=job.id, language="de", status=VA.WAITING).all()
    assert waiting and not db_session.query(pipeline.RenderedShort).filter_by(film_job_id=job.id, language="de", status="done").count()
    assert db_session.query(pipeline.RenderedShort).filter_by(film_job_id=job.id, language="en", status="done").count()     # the other languages are not held
    item = VA.waiting(db_session, job.case_id, "de")[0]
    assert item["audio"] and item["hook"] and (tmp_path / json.loads(VA.script_of(db_session, waiting[0]).audit_json)["voice_audio"]).exists()


def test_an_approved_voice_is_filmed_as_it_is_and_written_again_it_waits_again(db_session, tmp_path, monkeypatch):
    job = _job(db_session, tmp_path)
    _setup(monkeypatch, tmp_path, ["de"])
    pipeline.produce_for_job(db_session, job)
    queue = db_session.query(pipeline.ShortProductionJob).filter_by(film_job_id=job.id, language="de", status=VA.WAITING).first()
    VA.decide(db_session, queue, approve=False)
    assert queue.status == "queued" and VA.script_of(db_session, queue).approval_state == "pending"
    queue.status = "running"
    db_session.commit()
    assert pipeline._process_short_job(db_session, queue, adapter=MockShortsTextAdapter())["status"] == VA.WAITING       # written and voiced again, waits again
    VA.decide(db_session, queue, approve=True)
    hook = VA.script_of(db_session, queue).hook
    queue.status = "running"
    db_session.commit()
    assert pipeline._process_short_job(db_session, queue, adapter=None)["status"] == "done"        # no writer is asked: the approved script is filmed
    assert VA.script_of(db_session, queue).hook == hook and queue.status == "done"


def test_a_language_without_the_rule_is_filmed_without_waiting(db_session, tmp_path, monkeypatch):
    job = _job(db_session, tmp_path)
    _setup(monkeypatch, tmp_path, [])
    pipeline.produce_for_job(db_session, job)
    assert not db_session.query(pipeline.ShortProductionJob).filter_by(film_job_id=job.id, status=VA.WAITING).count()
    assert VA.waiting(db_session, job.case_id) == []


def _parked(db_session, tmp_path, monkeypatch):
    job = _job(db_session, tmp_path)
    _setup(monkeypatch, tmp_path, ["de"])
    pipeline.produce_for_job(db_session, job)
    return db_session.query(pipeline.ShortProductionJob).filter_by(film_job_id=job.id, language="de", status=VA.WAITING).first()


def test_the_owners_corrected_words_are_voiced_as_written_and_wait_for_the_approval_again(db_session, tmp_path, monkeypatch):
    queue = _parked(db_session, tmp_path, monkeypatch)
    VA.edit(db_session, queue, "  Die Akte: mein eigener Anfang  ", "Die Akte: mein eigener Text")
    assert queue.status == "queued" and VA.script_of(db_session, queue).approval_state == VA.EDITED
    queue.status = "running"
    db_session.commit()
    assert pipeline._process_short_job(db_session, queue, adapter=None)["status"] == VA.WAITING          # no writer is asked: the words are his
    script = VA.script_of(db_session, queue)
    assert (script.hook, script.body, script.approval_state) == ("Die Akte: mein eigener Anfang", "Die Akte: mein eigener Text", "pending")
    assert VA.waiting(db_session, queue.case_id, "de")[0]["audio"]


def test_the_owners_words_that_cannot_be_voiced_come_back_to_him_with_the_reason_and_are_never_written_over(db_session, tmp_path, monkeypatch):
    queue = _parked(db_session, tmp_path, monkeypatch)
    VA.edit(db_session, queue, "Die Akte zu lang", "Die Akte " * 80)

    def too_long(db, job, candidate, script):
        raise pipeline.ShortFeedback(["the voice of this text is 30.0 s long; the Short must be 15 to 21 s"], {"hook": script.hook, "body": script.body})

    monkeypatch.setattr(pipeline, "_voice_script", too_long)
    queue.status = "running"
    db_session.commit()
    assert pipeline._process_short_job(db_session, queue, adapter=None)["status"] == "failed"
    assert VA.script_of(db_session, queue).hook == "Die Akte zu lang"
    item = VA.waiting(db_session, queue.case_id, "de")[0]
    assert "15 to 21 s" in item["error"] and item["audio"] is None
    VA.edit(db_session, queue, "Die Akte kurz", "Die Akte, kurzer Text")                      # he corrects them and they are voiced again
    assert queue.status == "queued"


def test_empty_words_are_refused(db_session, tmp_path, monkeypatch):
    import pytest

    queue = _parked(db_session, tmp_path, monkeypatch)
    with pytest.raises(ValueError):
        VA.edit(db_session, queue, "Hook", "  ")
