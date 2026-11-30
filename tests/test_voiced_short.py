"""A Short is told by the narrator for the Short itself: a different hook for each Short, a few words about the gripping stretch, and the invitation to the full story, 10 to 12 seconds in all."""

import json
from pathlib import Path
from types import SimpleNamespace
import subprocess

import pytest

from app.core.ai_config import ai_config
from app.core.media_tools import ffmpeg_bin, ffprobe_bin
from app.db.models import AppSetting, Case, FilmOpening, ShortCandidate, StoryVersion
from app.shortform import hooks as H
from app.shortform import pipeline
from app.shortform import voiced as V


def _voices(hook=3.0, body=9.0, cta=3.0):
    def part(seconds, text):
        words = text.split()
        step = seconds / len(words)
        return {"seconds": seconds, "path": "x.mp3", "words": [[w, round(i * step, 3), round((i + 1) * step - 0.05, 3)] for i, w in enumerate(words)]}

    return {"hook": part(hook, "He knelt beside her, one hand on her neck"), "body": part(body, "The call came at eight two. Nobody explains the silent call before it."), "cta": part(cta, "Click the link and I will tell you the whole story")}


def test_every_language_has_its_own_invitation_to_the_full_story():
    languages = ai_config.short_form.production.languages
    texts = [V.invitation(language) for language in languages]
    assert len(set(texts)) == len(languages) and all(t.strip() for t in texts)
    assert V.invitation("fa") == "روی لینک کلیک کن تا داستان کامل رو واست تعریف کنم."


def test_the_word_budget_follows_the_speaking_rate_and_keeps_the_estimate_inside_the_length_of_a_short():
    prod = ai_config.short_form.production
    for language in prod.languages:
        low, high = V.word_budget(language)
        for words in (low, high):
            seconds = V.estimate_seconds("hook " * 4, "word " * (words - 4), language)
            assert prod.min_seconds - 0.1 <= seconds <= prod.max_seconds + 0.1, (language, words, seconds)


def test_the_timeline_puts_a_pause_between_the_parts_and_a_tail_after_the_last_word():
    cfg = ai_config.short_form.voiced
    starts, seconds = V.timeline(_voices())
    assert starts == {"hook": 0.0, "body": round(3.0 + cfg.gap_seconds, 3), "cta": round(12.0 + 2 * cfg.gap_seconds, 3)}
    assert seconds == round(15.0 + 2 * cfg.gap_seconds + cfg.tail_seconds, 3)
    V.checked_length(seconds)


def test_a_voice_outside_the_length_of_a_short_is_refused_with_its_measured_length():
    starts, seconds = V.timeline(_voices(body=20.0))
    with pytest.raises(V.ShortLengthError) as refused:
        V.checked_length(seconds)
    assert refused.value.seconds == seconds > 25 and (refused.value.low, refused.value.high) == (15, 25)
    with pytest.raises(V.ShortLengthError):
        V.checked_length(V.timeline(_voices(1.5, 2.0, 2.0))[1])


def test_the_subtitles_are_the_spoken_words_in_short_groups_at_the_times_they_are_said():
    cfg = ai_config.short_form.voiced
    voices = _voices()
    starts, _ = V.timeline(voices)
    cues = V.cues_of(voices, starts)
    assert " ".join(c["text"] for c in cues) == " ".join(" ".join(w[0] for w in voices[p]["words"]) for p in V.PARTS)
    assert all(len(c["text"].split()) <= cfg.caption_words and len(c["text"]) <= cfg.caption_chars for c in cues)
    assert all(a["end"] <= b["start"] + 1e-6 for a, b in zip(cues, cues[1:], strict=False)) and cues[0]["start"] == 0.0
    assert cues[-1]["start"] >= starts["cta"]


@pytest.mark.skipif(not ffmpeg_bin(), reason="ffmpeg is required")
def test_the_audio_is_the_three_voices_over_a_quiet_music_bed_as_long_as_the_short(tmp_path, monkeypatch):
    def tone(name, seconds, frequency):
        path = tmp_path / name
        subprocess.run([ffmpeg_bin(), "-y", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency={frequency}:duration={seconds}", str(path)], check=True)
        return path

    voices = _voices()
    for part, seconds in (("hook", 3.0), ("body", 4.5), ("cta", 3.0)):
        voices[part]["path"] = str(tone(f"{part}.mp3", seconds, 440))
    monkeypatch.setattr(V.storage, "resolve", lambda path: path if hasattr(path, "exists") else __import__("pathlib").Path(path))
    starts, seconds = V.timeline(voices)
    out = V.mix(voices, starts, seconds, tone("bed.mp3", 20, 110), tmp_path / "mix.m4a")
    probe = subprocess.run([ffprobe_bin(), "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(out)], capture_output=True, text=True, check=True)
    assert abs(float(probe.stdout) - seconds) < 0.3


def test_the_music_bed_is_the_same_for_the_same_idea_in_every_language_and_a_missing_library_is_an_error(db_session, monkeypatch):
    class Track:
        def __init__(self, i):
            self.id, self.track_code, self.file_path, self.seconds = i, f"T{i}", f"t{i}.mp3", 22

    monkeypatch.setattr(V.CMU.ClipMusic, "active", lambda self: [Track(i) for i in range(5)])
    monkeypatch.setattr(V.storage, "resolve", lambda path: path)
    assert V.music_for(db_session, 1, "SFC_a")["track_id"] == V.music_for(db_session, 1, "SFC_a")["track_id"]
    monkeypatch.setattr(V.CMU.ClipMusic, "active", lambda self: [])
    with pytest.raises(RuntimeError, match="no bed"):
        V.music_for(db_session, 1, "SFC_a")


def _case_with_english_story(db):
    case = Case(canonical_title="Hooks proof", slug="hooks-proof", language="en")
    db.add(case)
    db.flush()
    story = StoryVersion(case_id=case.id, version=1, kind="final", narrative_angle="evidence", language="en", story_text="A story.", status="approved")
    db.add(story)
    db.flush()
    db.add(FilmOpening(case_id=case.id, language="en", kind="master", story_version_id=story.id, version=1, status="valid", opening_json=json.dumps({"hook": "The film's own hook"})))
    db.commit()
    return case, story


def test_the_english_hooks_are_made_once_by_the_opening_director_without_the_films_own_hook_and_each_short_gets_its_own(db_session, monkeypatch):
    case, story = _case_with_english_story(db_session)
    asked = []

    class Writer:
        async def short_hooks(self, db, case, version, taken, count, max_words, bp_row=None):
            asked.append((taken, count, max_words))
            return [{"text": f"Hook number {i}", "kind": "moment"} for i in range(count)]

    monkeypatch.setattr(H, "_blueprint_of", lambda db, version: None)
    hooks = H.english_hooks(db_session, case, Writer())
    assert hooks == [f"Hook number {i}" for i in range(5)] and asked == [(["The film's own hook"], 5, 10)]
    assert H.english_hooks(db_session, case, Writer()) == hooks and len(asked) == 1          # kept, not asked again
    assert len({H.hook_at(db_session, case, i) for i in range(5)}) == 5
    with pytest.raises(H.HooksError, match="no hook of its own"):
        H.hook_at(db_session, case, 5)
    assert db_session.get(AppSetting, f"shorts:hooks:{case.id}:{story.id}") is not None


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
    assert [H.index_of(db_session, job, r) for r in (rows[2], rows[0])] == [0, 1]
    with pytest.raises(RuntimeError, match="not one of the Shorts"):
        H.index_of(db_session, job, rows[1])


def test_a_script_that_does_not_fit_the_short_is_given_back_to_the_writer_with_the_problem(db_session, monkeypatch):
    from test_shorts_production import _job

    job = _job(db_session, None)
    candidate = ShortCandidate(case_id=job.case_id, film_job_id=job.id, stable_key="a", status="selected", source_start_seconds=3.0)
    db_session.add(candidate)
    db_session.flush()
    db_session.add(pipeline.RenderedShort(case_id=job.case_id, candidate_id=candidate.id, film_job_id=job.id, language="en", status="queued"))
    db_session.commit()
    monkeypatch.setattr(pipeline.H, "hook_at", lambda db, case, index: "The log fixed the last known time")

    class Writer:
        call_counts = {"shorts.write": 0}

        def __init__(self):
            self.asked = []

        def write(self, db, case_id, payload):
            self.asked.append(payload)
            return {"hook": "The log fixed the last known time", "body": "evidence " * 60}, None

        def audit(self, db, case_id, payload):
            return {"approved": True}, None

    writer = Writer()
    with pytest.raises(pipeline.ShortFeedback) as refused:
        pipeline._write_script(db_session, job, candidate, "en", writer)
    assert "must be 15 to 25 s" in refused.value.problems[0] and refused.value.previous["hook"] == "The log fixed the last known time"
    assert writer.asked[0]["hook_seed"] == "The log fixed the last known time" and writer.asked[0]["words"] == list(V.word_budget("en"))
    with pytest.raises(pipeline.ShortFeedback):
        pipeline._write_script(db_session, job, candidate, "en", writer, feedback=refused.value)
    assert writer.asked[1]["problems"] == refused.value.problems and writer.asked[1]["previous"] == refused.value.previous


def test_a_voice_that_is_too_long_comes_back_to_the_writer_with_the_words_it_should_have(db_session, monkeypatch):
    from test_shorts_production import _job

    job = _job(db_session, None)
    candidate = ShortCandidate(case_id=job.case_id, film_job_id=job.id, stable_key="a", status="selected", source_start_seconds=3.0)
    db_session.add(candidate)
    db_session.flush()
    script = pipeline.ShortFormScript(concept_id=1, candidate_id=candidate.id, language="en", hook="one two three four five", body=" ".join(["word"] * 25), cta=V.invitation("en"), target_duration=11, caption_text="", captions_json="[]", content_hash="x", audit_json="{}")

    async def speak(db, case_id, language, key, texts, renderer=None):
        return _voices(hook=6.0, body=18.0, cta=4.0)

    monkeypatch.setattr(pipeline.V, "speak", speak)
    with pytest.raises(pipeline.ShortFeedback) as refused:
        pipeline._voice_script(db_session, job, candidate, script)
    assert "30 words and take 24.0 s" in refused.value.problems[0] and "words in all" in refused.value.problems[0]


def test_a_language_with_a_measured_short_rate_gets_a_smaller_word_budget_than_the_narrators_rate():
    assert V._wpm("ar") == 118 and V._wpm("en") == ai_config.host.words_per_minute["en"]
    assert V.word_budget("ar")[1] < V.word_budget("en")[1]


def test_a_finished_short_becomes_the_clip_the_studio_plays_and_publishes(db_session, tmp_path, monkeypatch):
    from app.shortform import studio_clip
    from test_shorts_production import _job

    job = _job(db_session, tmp_path)
    candidate = ShortCandidate(case_id=job.case_id, film_job_id=job.id, stable_key="a", status="selected", source_start_seconds=5.0)
    db_session.add(candidate)
    db_session.flush()
    video = tmp_path / "short.mp4"
    video.write_bytes(b"x" * 10)
    monkeypatch.setattr(studio_clip.storage, "resolve", lambda path: video)
    monkeypatch.setattr(studio_clip, "_seconds", lambda path: 10.5)
    script = pipeline.ShortFormScript(concept_id=1, candidate_id=candidate.id, language="en", hook="A hook", body="A body.", cta=V.invitation("en"), target_duration=11, caption_text="", captions_json="[]", content_hash="x", audit_json="{}")
    db_session.add(script)
    db_session.flush()
    render = pipeline.RenderedShort(case_id=job.case_id, candidate_id=candidate.id, film_job_id=job.id, language="en", status="done", script_id=script.id, video_path="shorts/a.mp4")
    db_session.add(render)
    db_session.commit()
    clip = studio_clip.sync(db_session, render)
    assert clip.clip_key == "C1" and clip.status == "valid" and json.loads(clip.media_json)["video"]["seconds"] == 10.5
    assert json.loads(clip.script_json)["narration"] == f"A hook A body. {V.invitation('en')}"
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
