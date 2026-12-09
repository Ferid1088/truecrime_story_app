"""What a Short shows and how the Studio gets it: the place of a Short among its film's Shorts, the Short as the Studio's clip, the pictures of approved photographs with a woman's face."""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.ai_config import ai_config
from app.core.media_tools import ffmpeg_bin, ffprobe_bin
from app.db.models import ShortCandidate
from app.shortform import pipeline, studio_clip
from app.shortform import turns as TU


def test_a_short_has_the_place_of_its_start_among_the_shorts_of_its_film_job(db_session):
    from test_shorts_production import _job

    job = _job(db_session, None)
    rows = [ShortCandidate(case_id=job.case_id, film_job_id=job.id, stable_key=key, status="selected", source_start_seconds=start) for key, start in (("a", 90.0), ("b", 10.0), ("c", 20.0))]
    db_session.add_all(rows)
    db_session.flush()
    for row in rows[:1] + rows[2:]:
        for language in ("en", "de"):
            db_session.add(pipeline.RenderedShort(case_id=job.case_id, candidate_id=row.id, film_job_id=job.id, language=language, status="queued"))
    db_session.commit()
    assert [studio_clip.index_of(db_session, job, r) for r in (rows[2], rows[0])] == [0, 1]
    with pytest.raises(RuntimeError, match="not one of the Shorts"):
        studio_clip.index_of(db_session, job, rows[1])


def test_a_finished_short_becomes_the_clip_the_studio_plays_and_publishes(db_session, tmp_path, monkeypatch):
    from test_shorts_production import _job

    job = _job(db_session, tmp_path)
    candidate = ShortCandidate(case_id=job.case_id, film_job_id=job.id, stable_key="a", status="selected", source_start_seconds=5.0)
    db_session.add(candidate)
    db_session.flush()
    video = tmp_path / "short.mp4"
    video.write_bytes(b"x" * 10)
    monkeypatch.setattr(studio_clip.storage, "resolve", lambda path: video)
    monkeypatch.setattr(studio_clip, "_seconds", lambda path: 10.5)
    script = pipeline.ShortFormScript(concept_id=1, candidate_id=candidate.id, language="en", hook="A hook", body="A body.", cta=TU.closing_text("en"), target_duration=11, caption_text="", captions_json="[]", content_hash="x", audit_json="{}")
    db_session.add(script)
    db_session.flush()
    render = pipeline.RenderedShort(case_id=job.case_id, candidate_id=candidate.id, film_job_id=job.id, language="en", status="done", script_id=script.id, video_path="shorts/a.mp4")
    db_session.add(render)
    db_session.commit()
    clip = studio_clip.sync(db_session, render)
    assert clip.clip_key == "C1" and clip.status == "valid" and json.loads(clip.media_json)["video"]["seconds"] == 10.5
    assert json.loads(clip.script_json)["narration"] == f"A hook A body. {TU.closing_text('en')}"
    assert studio_clip.sync(db_session, render).id == clip.id          # the same Short is not made a clip twice
    script.body = "A new body."
    db_session.commit()
    assert studio_clip.sync(db_session, render).version == 2


def test_a_short_from_pictures_has_the_length_of_the_voice_and_a_frame_cut_around_the_womans_face(tmp_path):
    from PIL import Image

    from app.shortform.export import _picture_frame, build_export_package

    wide = tmp_path / "wide.jpg"
    Image.new("RGB", (1600, 900), (80, 60, 60)).save(wide)
    frame = _picture_frame({"path": str(wide), "box": [0.8, 0.3, 0.9, 0.5]}, tmp_path / "frame.png")
    with Image.open(frame) as made:
        assert made.size == (round(1080 * 1.2), round(1920 * 1.2))
    audio = tmp_path / "voice.m4a"
    subprocess.run([ffmpeg_bin(), "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=300:duration=6", "-c:a", "aac", str(audio)], check=True)
    manifest = build_export_package(tmp_path / "out", language="en", title="T", narration=["a", "b"], duration_seconds=6, audio_source=audio, captions_burned_in=False,
                                    pictures=[{"path": str(wide), "box": None, "code": "VIS_1"}, {"path": str(wide), "box": [0.8, 0.3, 0.9, 0.5], "code": "VIS_2"}])
    seconds = float(subprocess.run([ffprobe_bin(), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(tmp_path / "out" / "short.mp4")], capture_output=True, text=True).stdout)
    assert manifest["pictures"] == ["VIS_1", "VIS_2"] and 5.5 <= seconds <= 6.5


def test_each_picture_of_a_short_is_shown_in_its_turn(tmp_path):
    from PIL import Image, ImageStat

    from app.shortform.export import build_export_package

    red, blue = tmp_path / "red.jpg", tmp_path / "blue.jpg"
    Image.new("RGB", (1600, 900), (200, 20, 20)).save(red)
    Image.new("RGB", (1600, 900), (20, 20, 200)).save(blue)
    audio = tmp_path / "voice.m4a"
    subprocess.run([ffmpeg_bin(), "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=300:duration=6", "-c:a", "aac", str(audio)], check=True)
    build_export_package(tmp_path / "out", language="en", title="T", narration=["a"], duration_seconds=6, audio_source=audio, captions_burned_in=False,
                         pictures=[{"path": str(red), "box": None, "code": "R"}, {"path": str(blue), "box": None, "code": "B"}])
    colours = []
    for at in (1, 5):
        frame = tmp_path / f"at{at}.png"
        subprocess.run([ffmpeg_bin(), "-y", "-v", "error", "-ss", str(at), "-i", str(tmp_path / "out" / "short.mp4"), "-frames:v", "1", str(frame)], check=True)
        with Image.open(frame) as image:
            colours.append(ImageStat.Stat(image.convert("RGB")).mean)
    assert colours[0][0] > colours[0][2] and colours[1][2] > colours[1][0]


def test_only_photographs_with_a_womans_face_are_chosen_and_too_few_is_an_error(db_session, monkeypatch):
    import asyncio

    from app.shortform import short_pictures as SP

    case = SimpleNamespace(id=1)
    assets = [SimpleNamespace(id=i, asset_code=f"VIS_{i}", local_path=f"p{i}.jpg") for i in (1, 2, 3, 4)]
    verdicts = {1: {"faces": 1, "female_faces": 0, "box": None}, 2: {"faces": 2, "female_faces": 1, "box": None}, 3: {"faces": 1, "female_faces": 1, "box": [0.4, 0.2, 0.6, 0.4]}, 4: {"faces": 0, "female_faces": 0, "box": None}}
    monkeypatch.setattr(SP, "approved", lambda db, case_id: assets)
    monkeypatch.setattr(SP.storage, "resolve", lambda path: Path(path))
    monkeypatch.setattr(SP.FR, "verdict", lambda asset: None)

    async def inspect(db, case, asset):
        return verdicts[asset.id]

    monkeypatch.setattr(SP.FR, "inspect", inspect)
    chosen = asyncio.run(SP.with_women(db_session, case, 2))
    assert [c["asset_id"] for c in chosen] == [3, 2]                     # the one with a located face first; the man's and the empty one never
    with pytest.raises(SP.NoWomenPictures, match="only 2 approved photographs"):
        asyncio.run(SP.with_women(db_session, case, 3))
    assert len(asyncio.run(SP.with_women(db_session, case, 6, minimum=2))) == 2           # fewer than the length asks for is enough above the minimum: each stays longer
    monkeypatch.setattr(ai_config.short_form.voiced, "other_photo_case_ids", [case.id])
    filled = asyncio.run(SP.with_women(db_session, case, 3))
    assert [c["female_faces"] > 0 for c in filled][:2] == [True, True] and len(filled) == 3, "the owner allowed other photographs: the ones with a woman come first, the rest fill up"
