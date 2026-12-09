"""Owner decision 2026-11-26: the voice of a Persian Short is approved by the owner before the Short is filmed (the language is set in `short_form.production.voice_approval_languages`)."""

import json
from pathlib import Path

from test_shorts_production import _cut_without_a_provider, _fake_export, _job  # noqa: F401  (the autouse fixture that stands in for the paid voice)

from app.shortform import pipeline
from app.shortform import voice_approval as VA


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


def test_an_approved_voice_is_filmed_as_it_is_and_one_that_is_not_approved_is_cut_again_and_waits_again(db_session, tmp_path, monkeypatch):
    job = _job(db_session, tmp_path)
    _setup(monkeypatch, tmp_path, ["de"])
    pipeline.produce_for_job(db_session, job)
    queue = db_session.query(pipeline.ShortProductionJob).filter_by(film_job_id=job.id, language="de", status=VA.WAITING).first()
    VA.decide(db_session, queue, approve=False)
    assert queue.status == "queued" and VA.script_of(db_session, queue).approval_state == "pending"
    queue.status = "running"
    db_session.commit()
    assert pipeline._process_short_job(db_session, queue)["status"] == VA.WAITING       # cut and voiced again, waits again
    VA.decide(db_session, queue, approve=True)
    hook = VA.script_of(db_session, queue).hook
    queue.status = "running"
    db_session.commit()
    assert pipeline._process_short_job(db_session, queue)["status"] == "done"        # the approved script is filmed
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
