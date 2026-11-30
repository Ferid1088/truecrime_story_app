"""Offline production-worker proofs for Prompt 10G's isolation contract."""

import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path

import pytest

from app.core import media_tools
from app.db.models import (
    Artifact,
    Case,
    DocumentaryJob,
    EditLog,
    EditorialBlueprint,
    ShortCandidate,
    StoryVersion,
    Video,
)
from app.documentary.jobs import plan_stages
from app.providers.generation.base import GenerationResult
from app.shortform import export, pipeline
from app.shortform.agents import MockShortsTextAdapter
from app.shortform.selection import evaluate_candidate


@pytest.fixture(autouse=True)
def _voiced_without_a_provider(monkeypatch, tmp_path):
    """The hook of a Short and its voice come from paid providers: fakes stand in here (the voiced path itself is proved in test_voiced_short.py)."""
    monkeypatch.setattr(pipeline.H, "hook_at", lambda db, case, index: "The log fixed the last known time")

    def voiced(db, job, candidate, script):
        audio = tmp_path / f"voice_{candidate.stable_key}_{script.language}.m4a"
        audio.write_bytes(b"audio")
        cues = [{"start": 0.1, "end": 1.0, "text": script.hook}]
        script.caption_text, script.captions_json = script.hook, json.dumps(cues)
        return pipeline.V.Voiced(voices={}, starts={}, seconds=16.0, cues=cues, audio=audio)

    monkeypatch.setattr(pipeline, "_voice_script", voiced)
    monkeypatch.setattr(pipeline, "_women_pictures", lambda db, job, candidate, language, seconds: [{"asset_id": 1, "code": "VIS_1", "faces": 1, "female_faces": 1, "box": None, "path": "x.jpg"}])
    monkeypatch.setattr(pipeline.studio_clip, "sync", lambda db, render, seconds=None: None)         # the Studio's clip is proved in test_voiced_short.py


def _job(db, tmp_path, status="completed"):
    suffix = db.query(Case).count() + 1
    case = Case(canonical_title=f"Shorts proof {suffix}", slug=f"shorts-proof-{suffix}", language="en")
    db.add(case)
    db.flush()
    story = StoryVersion(case_id=case.id, version=1, kind="final", narrative_angle="evidence",
                         language="en", story_text="A finished evidence-led story.", status="approved")
    db.add(story)
    db.flush()
    db.add(StoryVersion(case_id=case.id, version=1, kind="localized", language="de",
                        narrative_angle="evidence", story_text="Die Akte legt die letzte Zeit fest.",
                        status="approved"))
    job = DocumentaryJob(case_id=case.id, master_version_id=story.id, languages_json='["en", "de"]',
                         status=status, stages_json=json.dumps(plan_stages(["en", "de"])))
    db.add(job)
    db.flush()
    db.add(EditorialBlueprint(
        case_id=case.id, story_version_id=story.id, status="valid",
        blueprint_json=json.dumps({"beats": [
            {"id": "B1", "text": "The log fixes the last known time", "start_seconds": 3, "end_seconds": 30},
            {"id": "B2", "text": "A second record contradicts the first", "start_seconds": 31, "end_seconds": 58},
        ]}),
    ))
    for language in ("en", "de"):
        db.add(Video(case_id=case.id, job_id=job.id, language=language, state="rendered"))
    db.commit()
    return job


def _fake_export(output_dir: Path, **kwargs):
    from app.core.media_tools import ffmpeg_bin

    manifest = {"video": "short.mp4", "cover": "cover.png", "subtitles": "subtitles.srt",
                "captions_burned_in": False, "rights": {"status": "cleared"},
                "disclosure": {"required": True, "label": "AI-assisted narration",
                               "platforms": ["youtube", "tiktok", "meta"]}}
    for name in ("cover.png", "subtitles.srt"):
        (output_dir / name).write_bytes(name.encode())
    subprocess.run([ffmpeg_bin(), "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=64x64:d=30",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(output_dir / "short.mp4")], check=True)
    (output_dir / "manifest.json").write_text(json.dumps(manifest))
    return manifest


def test_finished_film_starts_isolated_language_shorts(db_session, tmp_path, monkeypatch):
    job = _job(db_session, tmp_path)
    monkeypatch.setattr(pipeline.ai_config.documentary, "storage_dir", str(tmp_path / "cases"))
    monkeypatch.setattr(pipeline.storage, "rel", lambda path: str(Path(path).resolve().relative_to(tmp_path)))
    monkeypatch.setattr(pipeline, "build_export_package", _fake_export)

    result = pipeline.produce_for_job(db_session, job)

    assert result["status"] == "completed"
    rows = db_session.query(pipeline.RenderedShort).filter_by(film_job_id=job.id).all()
    assert result["renders"] == len(rows)
    assert {row.language for row in rows} == {"en", "de"}
    assert all((tmp_path / row.video_path).exists() for row in rows)
    stages = {row["name"]: row for row in json.loads(job.stages_json)}
    assert stages["short_selection"]["status"] == "done"
    assert stages["short_render:en"]["status"] == "done"
    assert stages["short_render:de"]["status"] == "done"


def test_short_failure_does_not_change_long_film_state(db_session, tmp_path, monkeypatch):
    job = _job(db_session, tmp_path)
    film = db_session.query(Video).filter_by(job_id=job.id, language="en").one()
    long_film = tmp_path / "long-film.mp4"
    long_film.write_bytes(b"finished long film bytes")
    before_hash = hashlib.sha256(long_film.read_bytes()).hexdigest()
    film.file_path = str(long_film)
    db_session.commit()
    original_status = job.status

    def fail_de(output_dir: Path, **kwargs):
        if kwargs["language"] == "de":
            raise RuntimeError("injected short failure")
        return _fake_export(output_dir, **kwargs)

    monkeypatch.setattr(pipeline.ai_config.documentary, "storage_dir", str(tmp_path / "cases"))
    monkeypatch.setattr(pipeline.storage, "rel", lambda path: str(Path(path).resolve().relative_to(tmp_path)))
    monkeypatch.setattr(pipeline, "build_export_package", fail_de)
    result = pipeline.produce_for_job(db_session, job)

    db_session.refresh(job)
    assert job.status == original_status == "completed"
    assert result["errors"]
    assert db_session.query(pipeline.RenderedShort).filter_by(language="en", status="done").count() >= 1
    assert db_session.query(pipeline.RenderedShort).filter_by(language="de", status="failed").count() >= 1
    assert film.file_path == str(long_film)
    assert hashlib.sha256(long_film.read_bytes()).hexdigest() == before_hash


def test_shorts_do_not_start_before_finished_or_after_failed(db_session, tmp_path):
    for status in ("running", "failed"):
        job = _job(db_session, tmp_path, status=status)
        assert pipeline.produce_for_job(db_session, job)["status"] == "skipped"
        assert db_session.query(pipeline.ShortCandidate).filter_by(film_job_id=job.id).count() == 0


def test_real_film_render_fails_closed_without_caption_capability(tmp_path, monkeypatch):
    source = tmp_path / "finished-film.mp4"
    source.write_bytes(b"stand-in media")
    monkeypatch.setattr(export, "ffmpeg_caption_capability", lambda: {
        "available": False, "reason": "FFmpeg lacks libass/subtitles",
        "fix": "install ffmpeg-full",
    })
    with pytest.raises(export.FFmpegCapabilityError, match="FFmpeg lacks libass"):
        export.build_export_package(
            tmp_path / "short", source_video=source, narration=["Caption required"],
        )


def test_caption_capability_health_reports_binary_and_filters(monkeypatch):
    expected = {
        "available": True, "executable": "/configured/ffmpeg", "ffprobe": "/configured/ffprobe",
        "subtitles_filter": True, "ass_filter": True, "libass": True,
        "harfbuzz": True, "fribidi": True, "reason": None, "fix": None,
    }
    monkeypatch.setattr(export, "ffmpeg_caption_capability", lambda: expected)
    from app.api.system import health

    assert health()["short_form"]["caption_burn_in"] == expected


def test_media_tool_environment_overrides_typed_config(monkeypatch):
    monkeypatch.setenv("FFMPEG_BIN", "/tmp/test-ffmpeg")
    monkeypatch.setenv("FFPROBE_BIN", "/tmp/test-ffprobe")
    assert media_tools.ffmpeg_bin() == "/tmp/test-ffmpeg"
    assert media_tools.ffprobe_bin() == "/tmp/test-ffprobe"


def test_caption_capability_failure_marks_each_language_short_failed(db_session, tmp_path, monkeypatch):
    job = _job(db_session, tmp_path)
    source = tmp_path / "finished-film.mp4"
    source.write_bytes(b"stand-in media")
    original_status = job.status
    monkeypatch.setattr(pipeline, "build_export_package", export.build_export_package)
    monkeypatch.setattr(export, "ffmpeg_caption_capability", lambda: {
        "available": False, "reason": "FFmpeg lacks libass/subtitles",
        "fix": "install ffmpeg-full",
    })

    result = pipeline.produce_for_job(db_session, job)

    db_session.refresh(job)
    rows = db_session.query(pipeline.RenderedShort).filter_by(film_job_id=job.id).all()
    assert result["errors"]
    assert rows and {row.language for row in rows} == {"en", "de"}
    assert all(row.status == "failed" and "FFmpeg lacks libass" in row.error for row in rows)
    assert all(row.video_path is None for row in rows)
    assert job.status == original_status == "completed"


def test_finished_job_is_persisted_in_durable_queue(db_session):
    job = _job(db_session, Path("/tmp"))
    row = pipeline.enqueue_for_finished_job(db_session, job.id)
    assert row is not None
    assert row.stage == "selection"
    assert row.status == "queued"
    assert db_session.query(pipeline.ShortProductionJob).filter_by(film_job_id=job.id).count() == 1


def test_caption_edit_scope_rebuilds_only_one_language_short(db_session, tmp_path, monkeypatch):
    job = _job(db_session, tmp_path)
    monkeypatch.setattr(pipeline.ai_config.documentary, "storage_dir", str(tmp_path / "cases"))
    monkeypatch.setattr(pipeline.storage, "rel", lambda path: str(Path(path).resolve().relative_to(tmp_path)))
    monkeypatch.setattr(pipeline, "build_export_package", _fake_export)
    pipeline.produce_for_job(db_session, job)
    target = (db_session.query(pipeline.RenderedShort)
              .filter_by(film_job_id=job.id, language="de").first())
    assert target is not None
    candidate = db_session.get(ShortCandidate, target.candidate_id)
    assert candidate is not None
    artifacts = (db_session.query(Artifact)
                 .filter_by(stage_job_id=job.id, type="short_render", language="de")
                 .all())
    artifact = next((row for row in artifacts
                     if json.loads(row.scope_json or "{}").get("short_id") == candidate.stable_key), None)
    assert artifact is not None
    before = {row.id: row.content_hash for row in db_session.query(pipeline.RenderedShort)
              .filter_by(film_job_id=job.id).all()}
    edit = EditLog(
        actor="test", scope_type="short_form", scope_id=str(target.id), status="previewed",
        scope_preview_json=json.dumps({
            "job_id": job.id, "artifact_ids": [artifact.id],
            "stage_names": ["short_render:de"], "action": "edit",
            "edit": {"caption": "A revised German caption."},
        }), result_json="{}",
    )
    db_session.add(edit)
    db_session.commit()

    pipeline._update_scoped_stage(db_session, edit)

    after = {row.id: row.content_hash for row in db_session.query(pipeline.RenderedShort)
             .filter_by(film_job_id=job.id).all()}
    assert after[target.id] != before[target.id]
    assert {key: value for key, value in after.items() if key != target.id} == {
        key: value for key, value in before.items() if key != target.id
    }


def _run_queued_selection(db_session, job, monkeypatch):
    selection = pipeline.enqueue_for_finished_job(db_session, job.id)
    assert selection is not None
    claimed = pipeline.claim_next_short_job(db_session, "test-selection", film_job_id=job.id)
    assert claimed == selection.id
    assert pipeline.run_short_queue_job(claimed) ["status"] == "queued"
    return db_session.query(pipeline.ShortProductionJob).filter_by(
        film_job_id=job.id, stage="script_render").order_by(pipeline.ShortProductionJob.id).all()


def test_provider_adapter_counter_and_native_language_payload(db_session, tmp_path, monkeypatch):
    job = _job(db_session, tmp_path)
    monkeypatch.setattr(pipeline.ai_config.documentary, "storage_dir", str(tmp_path / "cases"))
    monkeypatch.setattr(pipeline.storage, "rel", lambda path: str(Path(path).resolve().relative_to(tmp_path)))
    monkeypatch.setattr(pipeline, "build_export_package", _fake_export)
    adapter = MockShortsTextAdapter()

    result = pipeline.produce_for_job(db_session, job, adapter=adapter)

    assert result["status"] == "completed"
    assert adapter.call_counts["shorts.write"] == result["renders"]
    scripts = db_session.query(pipeline.ShortFormScript).filter(
        pipeline.ShortFormScript.language == "de").all()
    assert scripts and all("Die Akte" in script.body for script in scripts)


def test_reveal_firewall_rejects_a_short_that_spoils(db_session):
    result = evaluate_candidate({
        "allowed_reveals": ["last-known-time"],
        "text_reveals": ["case-outcome"],
        "claims": [], "asset_details": [], "hook": "What happened?", "cta": "Learn more",
        "duration": 30,
    })
    assert result["passed_hard_gates"] is False
    assert result["gate_results"]["RevealFirewall"]["passed"] is False


def test_durable_queue_auto_start_and_restart_reuses_rows(db_session, tmp_path, monkeypatch):
    job = _job(db_session, tmp_path)
    monkeypatch.setattr(pipeline.ai_config.documentary, "storage_dir", str(tmp_path / "cases"))
    monkeypatch.setattr(pipeline.storage, "rel", lambda path: str(Path(path).resolve().relative_to(tmp_path)))
    monkeypatch.setattr(pipeline, "build_export_package", _fake_export)
    adapter = MockShortsTextAdapter()
    monkeypatch.setattr(pipeline, "ProviderShortsTextAdapter", lambda: adapter)

    queue_rows = _run_queued_selection(db_session, job, monkeypatch)
    first = queue_rows[0]
    assert pipeline.claim_next_short_job(db_session, "test-crashed-worker", film_job_id=job.id) == first.id
    db_session.refresh(first)
    first.heartbeat_at = first.updated_at - timedelta(seconds=pipeline.SHORT_QUEUE_LEASE_SECONDS + 1)
    db_session.commit()
    assert pipeline.reap_short_jobs(db_session, lease_seconds=1) == [first.id]
    reclaimed = pipeline.claim_next_short_job(db_session, "test-restarted-worker", film_job_id=job.id)
    assert reclaimed == first.id
    assert pipeline.run_short_queue_job(reclaimed)["status"] == "done"
    for row in queue_rows[1:]:
        assert pipeline.claim_next_short_job(db_session, "test-worker", film_job_id=job.id) == row.id
        assert pipeline.run_short_queue_job(row.id)["status"] == "done"
    db_session.expire_all()
    assert db_session.query(pipeline.ShortProductionJob).filter_by(film_job_id=job.id, status="done").count() == len(queue_rows) + 1
    assert db_session.query(pipeline.RenderedShort).filter_by(film_job_id=job.id).count() == len(queue_rows)
    assert len({row.content_hash for row in db_session.query(pipeline.RenderedShort).filter_by(film_job_id=job.id)}) == len(queue_rows)


def test_running_or_failed_film_never_enqueues_shorts(db_session, tmp_path):
    for status in ("running", "failed"):
        job = _job(db_session, tmp_path, status=status)
        assert pipeline.enqueue_for_finished_job(db_session, job.id) is None
        assert db_session.query(pipeline.ShortProductionJob).filter_by(film_job_id=job.id).count() == 0


def test_durable_failure_isolated_from_film_and_other_language(db_session, tmp_path, monkeypatch):
    job = _job(db_session, tmp_path)
    film = db_session.query(Video).filter_by(job_id=job.id, language="en").one()
    long_film = tmp_path / "finished-long-film.mp4"
    long_film.write_bytes(b"immutable long-film bytes")
    before = hashlib.sha256(long_film.read_bytes()).hexdigest()
    film.file_path = str(long_film)
    db_session.commit()
    monkeypatch.setattr(pipeline.ai_config.documentary, "storage_dir", str(tmp_path / "cases"))
    monkeypatch.setattr(pipeline.storage, "rel", lambda path: str(Path(path).resolve().relative_to(tmp_path)))
    def fail_german(output_dir: Path, **kwargs):
        if kwargs["language"] == "de":
            raise RuntimeError("injected durable Shorts failure")
        return _fake_export(output_dir, **kwargs)
    monkeypatch.setattr(pipeline, "build_export_package", fail_german)
    adapter = MockShortsTextAdapter()
    monkeypatch.setattr(pipeline, "ProviderShortsTextAdapter", lambda: adapter)

    queue_rows = _run_queued_selection(db_session, job, monkeypatch)
    for row in queue_rows:
        assert pipeline.claim_next_short_job(db_session, "failure-test-worker", film_job_id=job.id) == row.id
        pipeline.run_short_queue_job(row.id)

    db_session.refresh(job)
    assert job.status == "completed"
    assert hashlib.sha256(long_film.read_bytes()).hexdigest() == before
    assert db_session.query(pipeline.RenderedShort).filter_by(film_job_id=job.id, language="en", status="done").count() > 0
    assert db_session.query(pipeline.RenderedShort).filter_by(film_job_id=job.id, language="de", status="failed").count() > 0


class _RecordedProvider:
    """Recorded structured responses used to exercise the provider adapter offline."""

    name = "recorded-provider"

    def __init__(self, writer, *, cost=0.01):
        self.writer = writer
        self.cost = cost
        self.calls = []

    def is_configured(self):
        return True

    async def check_health(self):
        return True

    async def generate_text(self, role, system, user, images=None):  # pragma: no cover - structured only
        raise AssertionError(f"unexpected text generation for {role}")

    async def generate_structured(self, role, system, user, images=None):
        self.calls.append(role)
        payload = self.writer
        return payload, GenerationResult(
            text=json.dumps(payload), model="recorded-model", provider=self.name,
            input_tokens=100, output_tokens=50, total_tokens=150, cost_usd=self.cost,
            generation_id=f"recorded-{len(self.calls)}",
        )


def _recorded_queue_row(db_session, tmp_path, provider, monkeypatch, *, cap=None, language=None):
    job = _job(db_session, tmp_path)
    if cap is not None:
        from app.db.models import AppSetting

        db_session.add(AppSetting(key=f"shorts:cost_cap:{job.case_id}",
                                  value_json=json.dumps({"max_cost_usd": cap})))
        db_session.commit()
    monkeypatch.setattr(pipeline.ai_config.documentary, "storage_dir", str(tmp_path / "cases"))
    monkeypatch.setattr(pipeline.storage, "rel", lambda path: str(Path(path).resolve().relative_to(tmp_path)))
    monkeypatch.setattr(pipeline, "build_export_package", _fake_export)
    rows = _run_queued_selection(db_session, job, monkeypatch)
    row = next(row for row in rows if language is None or row.language == language)
    from app.utils import utc_now

    row.status, row.worker_id, row.attempts = "running", "recorded-worker", row.attempts + 1
    row.heartbeat_at = row.lease_until = utc_now()
    db_session.commit()
    result = pipeline._process_short_job(
        db_session, db_session.get(pipeline.ShortProductionJob, row.id),
        adapter=pipeline.ProviderShortsTextAdapter(provider),
    )
    db_session.refresh(row)
    db_session.refresh(job)
    return job, row, result


def test_recorded_provider_empty_answer_is_failed_with_persisted_reason(db_session, tmp_path, monkeypatch):
    provider = _RecordedProvider({})
    _, row, result = _recorded_queue_row(db_session, tmp_path, provider, monkeypatch, language="en")
    assert result["status"] == row.status == "failed"
    assert "incomplete" in row.error
    assert row.provider_cost_usd == pytest.approx(0.03)
    assert row.provider_call_count == 3


def test_recorded_provider_wrong_language_is_failed_with_persisted_reason(db_session, tmp_path, monkeypatch):
    writer = {
        "hook": "What happened next?",
        "body": "The evidence shows the final timeline and the record contradicts the first account clearly.",
        "cta": "Watch the full story.",
        "captions": [{"start": 0.1, "end": 4.0, "text": "The evidence shows the final timeline."}],
    }
    provider = _RecordedProvider(writer)
    job, row, result = _recorded_queue_row(db_session, tmp_path, provider, monkeypatch)
    assert result["status"] == row.status == "failed"
    assert "requested language de" in row.error
    assert job.status == "completed"


def test_recorded_provider_over_length_answer_is_failed_with_persisted_reason(db_session, tmp_path, monkeypatch):
    body = " ".join(["evidence"] * 106)
    writer = {"hook": "What happened next?", "body": body}
    provider = _RecordedProvider(writer)
    _, row, result = _recorded_queue_row(
        db_session, tmp_path, provider, monkeypatch, language="en"
    )
    assert result["status"] == row.status == "failed"
    assert "must be 15 to 25 s" in row.error


def test_provider_cost_cap_skips_short_without_blocking_long_film(db_session, tmp_path, monkeypatch):
    writer = {
        "hook": "What happened next?",
        "body": "The evidence shows the final timeline and the record contradicts the first account clearly.",
        "cta": "Watch the full story.",
        "captions": [{"start": 0.1, "end": 4.0, "text": "The evidence shows the final timeline."}],
    }
    provider = _RecordedProvider(writer, cost=0.01)
    job, row, result = _recorded_queue_row(
        db_session, tmp_path, provider, monkeypatch, cap=0.005, language="en"
    )
    assert result["status"] == row.status == "skipped", row.error
    assert "cost cap reached" in row.error
    assert row.provider_cost_usd == pytest.approx(0.01)
    assert row.provider_call_count == 1
    assert job.status == "completed"
    assert db_session.query(pipeline.RenderedShort).filter_by(film_job_id=job.id, status="done").count() == 0


def test_postgres_worker_death_requeues_and_renders_once(db_session, tmp_path, monkeypatch):
    from app.db.base import engine

    if engine.dialect.name != "postgresql":
        pytest.skip("requires PostgreSQL row-locking and a real worker process")
    job = _job(db_session, tmp_path)
    monkeypatch.setattr(pipeline.ai_config.documentary, "storage_dir", str(tmp_path / "cases"))
    monkeypatch.setattr(pipeline.storage, "rel", lambda path: str(Path(path).resolve().relative_to(tmp_path)))
    monkeypatch.setattr(pipeline, "build_export_package", _fake_export)
    monkeypatch.setattr(pipeline, "ProviderShortsTextAdapter", lambda: MockShortsTextAdapter())
    rows = _run_queued_selection(db_session, job, monkeypatch)
    queue = rows[0]

    database_url = engine.url.render_as_string(hide_password=False)
    child_code = f"""
import os, sys, time
sys.path.insert(0, {str(Path(__file__).resolve().parents[1])!r})
os.environ['TRUECRIME_DATABASE_URL'] = {database_url!r}
os.environ['DATABASE_URL'] = {database_url!r}
from app.db.base import SessionLocal
from app.shortform.pipeline import claim_next_short_job
db = SessionLocal()
claimed = claim_next_short_job(db, 'doomed-process', lease_seconds=0.2, film_job_id={job.id})
print(f'CLAIMED {{claimed}}', flush=True)
time.sleep(600)
"""
    env = os.environ.copy()
    env["TRUECRIME_DATABASE_URL"] = database_url
    env["DATABASE_URL"] = database_url
    proc = subprocess.Popen(
        [sys.executable, "-c", child_code], cwd=Path(__file__).resolve().parents[1],
        env=env, stdout=subprocess.PIPE, text=True,
    )
    try:
        assert proc.stdout.readline().strip() == f"CLAIMED {queue.id}"
        os.kill(proc.pid, signal.SIGKILL)
        proc.wait(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
    db_session.expire_all()
    db_session.refresh(queue)
    assert queue.status == "running" and queue.attempts == 1
    time.sleep(0.35)
    assert pipeline.reap_short_jobs(db_session, lease_seconds=0.1) == [queue.id]
    assert pipeline.claim_next_short_job(db_session, "rescued-process", lease_seconds=1, film_job_id=job.id) == queue.id
    outcome = pipeline.run_short_queue_job(queue.id)
    db_session.refresh(queue)
    assert outcome["status"] == queue.status == "done"
    assert queue.attempts == 2
    assert db_session.query(pipeline.RenderedShort).filter_by(
        film_job_id=job.id, candidate_id=queue.candidate_id, language=queue.language
    ).count() == 1


def test_the_short_is_told_from_the_films_own_spoken_version_with_status_ready(db_session, tmp_path):
    job = _job(db_session, tmp_path)
    older = StoryVersion(case_id=job.case_id, version=9, kind="final", language="en",
                         narrative_angle="x", story_text="An older, unrelated English story.",
                         status="ready", is_best=True)
    spoken = StoryVersion(case_id=job.case_id, version=2, kind="spoken", language="en",
                          narrative_angle="x", story_text="The film's own spoken words.",
                          status="ready", master_version_id=job.master_version_id)
    rejected = StoryVersion(case_id=job.case_id, version=3, kind="spoken", language="en",
                            narrative_angle="x", story_text="A rejected redo.",
                            status="needs_revision", master_version_id=job.master_version_id)
    db_session.add_all([older, spoken, rejected])
    db_session.commit()
    assert pipeline._spoken_text(db_session, job, "en") == "The film's own spoken words."
    assert pipeline._spoken_text(db_session, job, "de") == "Die Akte legt die letzte Zeit fest."


def test_a_pilot_that_covers_every_beat_is_not_cut_and_a_shorter_one_keeps_host_and_logo():
    from app.documentary.jobs import render_cap_seconds

    bp = {"beats": [{"id": "B1"}, {"id": "B2"}, {"id": "B3"}]}
    script = {"timeline": {"story_seconds": 444.0, "host_seconds": 68.0, "intro_seconds": 6.0}}
    assert render_cap_seconds(bp, ["B1", "B2", "B3"], 420.0, script) is None
    assert render_cap_seconds(bp, ["B1", "B2"], 420.0, script) == 494.0
    assert render_cap_seconds(bp, ["B1"], 420.0, {}) == 420.0


def test_every_enabled_platform_gets_its_own_package_and_nothing_is_posted(tmp_path):
    import shutil

    from app.core.ai_config import ai_config
    from app.core.media_tools import ffmpeg_bin
    from app.shortform.export import build_export_package
    from app.shortform.platform_packages import build_platform_packages

    if not ffmpeg_bin():
        pytest.skip("ffmpeg is required")
    out = tmp_path / "short"
    build_export_package(out, language="en", title="Hook", narration=["a", "b", "c"], duration_seconds=16)
    packages = build_platform_packages(out, caption="Caption", cta="Watch the film", language="en")
    enabled = {n for n, p in ai_config.short_form.distribution.items() if p.enabled}
    assert set(packages) == enabled == {"youtube_short", "instagram_reel", "facebook_reel", "tiktok_video"}
    for name, package in packages.items():
        folder = out / "platforms" / name
        assert (folder / "short.mp4").exists() and (folder / "cover.png").exists()
        assert json.loads((folder / "package.json").read_text())["platform"] == name
        assert package["length_ok"] is True and package["publisher"] == {"mode": "stub", "posted": False}
        assert package["disclosure"]["required"] and package["caption"] == "Caption"
    # a short outside a platform's limits is flagged, not silently shipped
    shutil.rmtree(out / "platforms")
    build_export_package(out, language="en", title="Hook", narration=["a"], duration_seconds=6)
    short = build_platform_packages(out, caption="c", cta="x", language="en")
    assert short["tiktok_video"]["length_ok"] is False
    assert "outside" in short["tiktok_video"]["before_publishing"][0]


def test_a_short_rendered_before_packages_existed_gets_them_afterwards(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from app.documentary import storage
    from app.shortform.platform_packages import package_rendered_short

    monkeypatch.setattr(storage, "ROOT", tmp_path)
    short_dir = tmp_path / "data" / "s"
    short_dir.mkdir(parents=True)
    _fake_export(short_dir)
    short = SimpleNamespace(caption_text="c", cta="x", language="en", manifest_path="data/s/manifest.json",
                            files_json=json.dumps({"video": "data/s/short.mp4"}))
    committed = []
    packages = package_rendered_short(SimpleNamespace(commit=lambda: committed.append(1)), short)
    listed = json.loads(short.files_json)
    assert set(listed["platforms"]) == set(packages) and listed["video"] == "data/s/short.mp4"
    assert committed and (short_dir / "platforms" / "tiktok_video" / "package.json").exists()


def test_burned_in_captions_are_sized_for_the_caption_canvas_not_for_frame_pixels(tmp_path, monkeypatch):
    from app.core.ai_config import ai_config
    from app.shortform import export

    prod = ai_config.short_form.production
    seen = {}

    def fake_run(command, **kwargs):
        seen["filter"] = command[command.index("-vf") + 1]

    monkeypatch.setattr(export.subprocess, "run", fake_run)
    monkeypatch.setattr(export, "require_caption_capability", lambda: {})
    monkeypatch.setattr(export, "ffmpeg_bin", lambda: "ffmpeg")
    source = tmp_path / "film.mp4"
    source.write_bytes(b"x")
    export.build_export_package(tmp_path / "out", language="en", title="t", narration=["a", "b"],
                               duration_seconds=10, source_video=source, captions_burned_in=True)
    style = seen["filter"].split("force_style='")[1].rstrip("'")
    values = dict(part.split("=") for part in style.split(","))
    down, across = 288 / export.HEIGHT, 384 / export.WIDTH
    assert float(values["FontSize"]) == pytest.approx(prod.caption_font_px * down, abs=0.01)
    assert float(values["FontSize"]) < 20             # a frame-pixel size (72) would fill the screen
    assert int(values["MarginL"]) == round(prod.caption_side_margin_px * across)
    assert int(values["MarginV"]) == round(prod.caption_bottom_margin_px * down)


def test_a_short_is_cut_from_the_stretch_of_the_film_its_beats_are_in_with_the_films_own_subtitles():
    script = {"duration": 100.0, "beats": [{"beat_id": "B1", "start": 12.0, "end": 40.0},
                                           {"beat_id": "B2", "start": 40.0, "end": 90.0},
                                           {"beat_id": "B3", "start": 90.0, "end": 100.0}],
              "subtitles": [{"start": 12.5, "end": 16.5, "text": "It was about half past ten on the morning of August 4, 1892."},
                            {"start": 16.6, "end": 20.0, "text": "A second sentence."},
                            {"start": 90.0, "end": 94.0, "text": "Too late for the window."}]}
    from app.core.ai_config import ai_config

    target = ai_config.short_form.production.target_seconds
    assert pipeline.film_window(script, ["B1"]) == (12.0, 12.0 + target)
    assert pipeline.film_window(script, ["B2"]) == (40.0, 40.0 + target)
    assert pipeline.film_window(script, ["B3"]) == (100.0 - target, 100.0)       # kept inside the film
    assert pipeline.film_window(script, ["nope"]) is None and pipeline.film_window(None, ["B1"]) is None
    cues = pipeline.window_cues(script, 12.0, 12.0 + target)
    assert all(len(c["text"]) <= 42 and 0 <= c["start"] < c["end"] <= target for c in cues)
    assert " ".join(c["text"] for c in cues).startswith("It was about half past ten")
    assert cues[0]["start"] == pytest.approx(0.5) and cues[-1]["text"] == "A second sentence."
    assert not any("Too late" in c["text"] for c in cues)


def test_cards_inside_a_shorts_stretch_are_measured():
    from app.documentary.mvp.coverage import window_cards

    script = {"shots": [{"kind": "image", "start": 0, "end": 10}, {"kind": "black", "start": 10, "end": 30},
                        {"kind": "title", "start": 30, "end": 34}, {"kind": "image", "start": 34, "end": 60}]}
    assert window_cards(script, 5.0, 40.0) == (24.0, 24.0)
    assert window_cards(script, 34.0, 60.0) == (0.0, 0.0)


def test_the_export_uses_the_given_cues_with_their_real_times(tmp_path):
    from app.core.media_tools import ffmpeg_bin
    from app.shortform.export import build_export_package

    if not ffmpeg_bin():
        pytest.skip("ffmpeg is required")
    cues = [{"start": 0.5, "end": 3.0, "text": "First phrase."}, {"start": 3.4, "end": 7.0, "text": "Second phrase."}]
    manifest = build_export_package(tmp_path / "s", language="en", title="T", duration_seconds=8, cues=cues)
    got = manifest["subtitle_layout"]["cues"]
    assert [(c["start"], c["end"], c["text"]) for c in got] == [(0.5, 3.0, "First phrase."), (3.4, 7.0, "Second phrase.")]


def test_the_illustration_label_is_burned_into_the_vertical_short(tmp_path, monkeypatch):
    from app.shortform import export

    seen = {}

    def fake_run(command, **kwargs):
        seen["filter"] = command[command.index("-vf") + 1]

    monkeypatch.setattr(export.subprocess, "run", fake_run)
    monkeypatch.setattr(export, "require_caption_capability", lambda: {})
    monkeypatch.setattr(export, "ffmpeg_bin", lambda: "ffmpeg")
    source = tmp_path / "film.mp4"
    source.write_bytes(b"x")
    export.build_export_package(tmp_path / "out", language="en", title="t", duration_seconds=10,
                               source_video=source, captions_burned_in=True,
                               cues=[{"start": 0.5, "end": 3, "text": "A phrase."}],
                               labels=[{"start": 0.0, "end": 6.0, "text": "Illustrative image"}])
    assert seen["filter"].count("subtitles=") == 2 and "Alignment=6" in seen["filter"] and "Alignment=2" in seen["filter"]
    assert "Illustrative image" in (tmp_path / "out" / "labels.srt").read_text()
    seen.clear()
    export.build_export_package(tmp_path / "out2", language="en", title="t", duration_seconds=10,
                               source_video=source, captions_burned_in=True)
    assert seen["filter"].count("subtitles=") == 1
