"""Music/Audio director: clean narration, music only in the gaps,
silence as a choice, a track library with variety across films, and the
audit trail of every cue (acceptance tests K, L, M).

Sound generation is a fake (FakeSound from test_spoken_audio, sine
tones); FFmpeg normalizes the generated tracks like in production."""
import asyncio
import json
import shutil
import uuid

import pytest

from app.core.ai_config import ai_config
from app.core.fingerprint import input_fingerprint
from app.db.models import AudioPlan, Case, MusicLibraryMiss, MusicTrack, MusicUsage, StoryVersion
from app.documentary.audio_director import (
    MOOD_ALIASES, director_system_prompt, normalize_mood, validate_audio_plan,
)
from app.documentary.music import (
    DocumentaryMixer, MusicLibrary, _plan, film_key_for, music_history_snapshot,
    plan_placements, select_track,
)
from test_spoken_audio import FakeSound, _bp, _plan_item, _sine_mp3

needs_ffmpeg = pytest.mark.skipif(
    not shutil.which("ffmpeg"), reason="ffmpeg is required for audio tests")

_TONES: dict[bool, bytes] = {}


class QuickSound(FakeSound):
    """FakeSound with a short cached tone: the library still normalizes
    and stores every track, the tests just do not wait for 20 s cues."""

    async def generate(self, prompt, seconds, loop, influence):
        self.calls.append((prompt, seconds, loop))
        if loop not in _TONES:
            _TONES[loop] = _sine_mp3(1.5, 330 if loop else 550)
        return _TONES[loop], int(seconds * 11)


@pytest.fixture
def library(db_session, tmp_path, monkeypatch):
    """An empty track library in a temporary directory."""
    monkeypatch.setattr(ai_config.music_library, "dir", str(tmp_path / "lib"))

    def wipe():
        db_session.query(MusicLibraryMiss).delete()
        db_session.query(MusicUsage).delete()
        db_session.query(MusicTrack).delete()
        db_session.commit()

    wipe()
    sound = QuickSound()
    yield MusicLibrary(provider=sound), sound
    wipe()


def _case(db) -> Case:
    title = f"Music {uuid.uuid4().hex[:8]}"
    case = Case(canonical_title=title, slug=title.lower().replace(" ", "-"), language="en")
    db.add(case)
    db.commit()
    return case


# ---------------------------------------------------------------------------
# a narrated film: beats with real word timings
# ---------------------------------------------------------------------------

# (beat, first word at, words); words every 0.5 s, each 0.4 s long.
# Pauses after: B01 2.1 s, B02 10.1 s, B03 3.1 s, B04 4.1 s.
BEATS = [("B01", 0.0, 8), ("B02", 6.0, 8), ("B03", 20.0, 8),
         ("B04", 27.0, 8), ("B05", 35.0, 8)]


def _manifest(case_id=None, story_version_id=None, language="en") -> dict:
    words, spans = [], []
    for bid, t0, n in BEATS:
        ws = [{"word": f"{bid.lower()}w{i}", "start": round(t0 + 0.5 * i, 3),
               "end": round(t0 + 0.5 * i + 0.4, 3)} for i in range(n)]
        words += ws
        spans.append({"beat_id": bid, "start": ws[0]["start"], "end": ws[-1]["end"]})
    # alignment drift: B03's span ends before its last word does
    spans[2]["end"] = round(spans[2]["end"] - 0.9, 3)
    return {"case_id": case_id, "story_version_id": story_version_id,
            "language": language, "duration_seconds": words[-1]["end"],
            "timeline": {"beats": spans, "words": words}}


def _script(blueprint_id=None, **moods) -> dict:
    """beat_audio as the directed performance script carries it. Beds are
    requested on purpose: they must never reach the mix."""
    m = {"bridge": "investigation", "sting": "tension", **moods}
    return {"blueprint_id": blueprint_id, "beat_audio": {
        "B01": {"bed": "mystery", "bed_level": "low",
                "after": {"type": "breath", "seconds": 1.2}},
        "B02": {"bed": "tension", "bed_level": "very_low",
                "after": {"type": "music_bridge", "seconds": 10.0, "mood": m["bridge"],
                          "why": "the story moves to the police station"}},
        "B03": {"bed": "none", "bed_level": "very_low",
                "after": {"type": "silence", "seconds": 3.0, "mood": "melancholy",
                          "why": "the body is found; silence lets the fact land"}},
        "B04": {"bed": "none", "bed_level": "very_low",
                "after": {"type": "sting", "seconds": 3.0, "mood": m["sting"],
                          "why": "the alibi collapses"}},
        "B05": {"bed": "none", "after": {"type": "end", "seconds": 0.0}},
    }}


def _bridge_only(blueprint_id, mood="tension") -> dict:
    s = _script(blueprint_id, bridge=mood)
    for bid in ("B03", "B04"):
        s["beat_audio"][bid]["after"] = {"type": "breath", "seconds": 1.2}
    return s


def _assign(lib, db, manifest, script):
    return asyncio.run(DocumentaryMixer(lib).assign_tracks(manifest, script, db))


def _codes(chosen, roles=("music_bridge", "emotional_moment", "chapter_break", "sting")):
    return {p["track_code"] for p in chosen["placements"] if p["role"] in roles}


# ---------------------------------------------------------------------------
# K: no music under narration
# ---------------------------------------------------------------------------


def test_k_no_placement_overlaps_a_spoken_word():
    manifest = _manifest()
    places = plan_placements(manifest, _script())
    assert [p["role"] for p in places] == ["music_bridge", "silence", "sting"]
    words = manifest["timeline"]["words"]
    for p in places:
        start, end = p["start"], p["start"] + p["duration"]
        for w in words:
            assert end <= w["start"] + 1e-6 or start >= w["end"] - 1e-6, (p, w)


def test_k_cues_start_after_the_last_word_and_end_before_the_next():
    d = ai_config.audio_direction
    manifest = _manifest()
    words = manifest["timeline"]["words"]
    first = {bid: next(w for w in words if w["word"].startswith(bid.lower()))
             for bid, _, _ in BEATS}
    last = {bid: [w for w in words if w["word"].startswith(bid.lower())][-1]
            for bid, _, _ in BEATS}
    places = {p["after_beat"]: p for p in plan_placements(manifest, _script())}
    for bid, nxt in (("B02", "B03"), ("B04", "B05")):
        p = places[bid]
        assert p["start"] == pytest.approx(last[bid]["end"] + d.music_start_after_word_seconds)
        assert p["start"] + p["duration"] == pytest.approx(
            first[nxt]["start"] - d.music_end_before_word_seconds)
        assert p["fade_out"] <= p["duration"]  # fully faded before the next word
    # the drifted span: room tone starts after B03's real last word
    assert places["B03"]["start"] == pytest.approx(last["B03"]["end"])


def test_k_no_beds_when_narration_stays_clean(monkeypatch):
    assert ai_config.audio_direction.beds_under_narration is False
    places = plan_placements(_manifest(), _script())
    assert not [p for p in places if p["role"] == "bed"]
    # the older layout is still available as an explicit choice
    monkeypatch.setattr(ai_config.audio_direction, "beds_under_narration", True)
    assert [p for p in plan_placements(_manifest(), _script()) if p["role"] == "bed"]


def test_k_a_gap_too_short_for_a_cue_stays_empty():
    manifest = _manifest()
    script = _script()
    script["beat_audio"]["B01"]["after"] = {"type": "sting", "seconds": 2.0,
                                            "mood": "tension"}
    # B01 → B02: the next beat starts speaking 0.9 s after the last word
    b01, b02 = manifest["timeline"]["beats"][:2]
    first = next(w for w in manifest["timeline"]["words"] if w["word"] == "b02w0")
    first["start"] = b02["start"] = round(b01["end"] + 0.9, 3)
    first["end"] = round(first["start"] + 0.3, 3)
    places, skipped = _plan(manifest, script)
    assert "B01" not in {p["after_beat"] for p in places}
    assert skipped and skipped[0]["after_beat"] == "B01"
    assert skipped[0]["reason"].startswith("gap_too_short")


# ---------------------------------------------------------------------------
# L: the director's plan — gaps, silence, moods, reasons
# ---------------------------------------------------------------------------


def test_l_a_requested_bed_is_removed_with_an_adjustment():
    raw = {"beats": [_plan_item(b, "breath", 1.2) for b in ("B01", "B02", "B03", "B04")]
           + [_plan_item("B05", "end")]}
    raw["beats"][1]["bed"] = "tension"
    plan, rep = validate_audio_plan(raw, _bp())
    assert {pb["bed"] for pb in plan["beats"]} == {"none"}
    removed = [a for a in rep["adjustments"] if a.get("reason") == "no_music_under_narration"]
    assert len(removed) == 5 and removed[1]["bed"] == ["tension", "none"]
    assert rep["beds_removed"] == 5 and rep["status"] == "valid"
    # beds stay possible when the configuration allows them
    cfg = ai_config.audio_direction.model_copy(update={"beds_under_narration": True})
    plan, rep = validate_audio_plan(raw, _bp(), cfg)
    assert plan["beats"][1]["bed"] == "tension" and rep["beds_removed"] == 0


def test_l_every_music_or_silence_choice_keeps_its_reason(monkeypatch):
    # (chapter cards force chapter breaks at act ends: tested separately)
    monkeypatch.setattr(ai_config.chapters, "enabled", False)
    raw = {"beats": [
        _plan_item("B01", "breath", 1.2),
        _plan_item("B02", "silence", 3),
        {**_plan_item("B03", "sting", 3, mood="discovery"), "why": "the reveal"},
        {**_plan_item("B04", "emotional_moment", 10, mood="emotional"),
         "why": "grief for Leela"},
        _plan_item("B05", "end"),
    ]}
    raw["beats"][1]["after"]["why"] = "an unanswered question; silence is stronger"
    cfg = ai_config.audio_direction.model_copy(update={
        "min_seconds_between_music_moments": 0.0, "max_music_only_share": 0.5})
    plan, rep = validate_audio_plan(raw, _bp(), cfg)
    after = {pb["beat_id"]: pb["after"] for pb in plan["beats"]}
    assert "why" not in after["B01"] and "why" not in after["B05"]
    assert after["B02"]["why"] == "an unanswered question; silence is stronger"
    assert after["B03"]["why"] == "the reveal" and after["B03"]["mood"] == "discovery"
    # old vocabulary still validates: emotional → melancholy
    assert after["B04"]["mood"] == "melancholy"
    assert {"beat": "B04", "mood": ["emotional", "melancholy"],
            "reason": "mood_alias"} in rep["adjustments"]
    # silence is not music: it never counts toward the music-only share
    assert rep["silences"] == 1 and rep["music_moments"] == 2
    assert rep["music_only_seconds"] == pytest.approx(
        after["B03"]["seconds"] + after["B04"]["seconds"])


def test_l_a_guard_rail_change_is_part_of_the_reason(monkeypatch):
    # (chapter cards force chapter breaks at act ends: tested separately)
    monkeypatch.setattr(ai_config.chapters, "enabled", False)
    raw = {"beats": [_plan_item("B01", "breath", 1.2),
                     {**_plan_item("B02", "emotional_moment", 10), "why": "loss"},
                     _plan_item("B03", "breath", 1.2), _plan_item("B04", "breath", 1.2),
                     _plan_item("B05", "end")]}
    bp = _bp()
    bp["beats"][1]["emotional_load"] = "low"
    plan, _ = validate_audio_plan(raw, bp)
    after = plan["beats"][1]["after"]
    assert after["type"] == "music_bridge"
    assert after["why"].startswith("loss") and "emotional_moment_needs_emotional_beat" in after["why"]


def test_l_moods_follow_the_catalogue():
    moods = ai_config.audio_direction.moods
    assert {"suspense", "investigation", "melancholy", "discovery", "relief",
            "resolution", "uncertainty"} <= set(moods)
    assert MOOD_ALIASES == {"emotional": "melancholy", "reflective": "uncertainty"}
    assert normalize_mood("reflective") == "uncertainty"
    assert normalize_mood("Danger") == "danger"
    assert normalize_mood("epic", "emotional_moment") == "melancholy"
    assert normalize_mood(None, "music_bridge") == "mystery"


def test_l_director_prompt_is_a_music_and_audio_director():
    prompt = director_system_prompt()
    for needle in ("Music and Audio Director", "when the narrator speaks, there is no music",
                   "BEFORE a revelation", "SILENCE is a decision", "unanswered questions",
                   'never "suspense because it is true crime"', "chapter transitions",
                   "silent visual sequence", "three or four minutes", "scene changes",
                   '"why"'):
        assert needle in prompt, needle
    for mood in ai_config.audio_direction.moods:
        assert f"- {mood}:" in prompt
    assert 'always "none"' in prompt
    cfg = ai_config.audio_direction.model_copy(update={"beds_under_narration": True})
    assert "bed_level: very_low | low" in director_system_prompt(cfg)


@needs_ffmpeg
def test_l_silence_is_room_tone_and_cues_sit_in_gaps(db_session, library):
    lib, _ = library
    case = _case(db_session)
    manifest = _manifest(case.id)
    chosen = _assign(lib, db_session, manifest, _script(910001))
    spans = {s["beat_id"]: s for s in manifest["timeline"]["beats"]}
    order = [b for b, _, _ in BEATS]
    for p in chosen["placements"]:
        nxt = spans[order[order.index(p["after_beat"]) + 1]]
        assert p["start"] >= spans[p["after_beat"]]["end"] - 1e-6
        assert p["start"] + p["duration"] <= nxt["start"] + 1e-6
    silence = next(p for p in chosen["placements"] if p["role"] == "silence")
    track = db_session.get(MusicTrack, silence["track_id"])
    assert track.kind == "room_tone" and silence["mood"] == "neutral"
    assert silence["level_db"] == ai_config.audio_direction.room_tone_level_db
    music = [p for p in chosen["placements"] if p["role"] != "silence"]
    assert {db_session.get(MusicTrack, p["track_id"]).kind for p in music} == {"bridge", "sting"}


# ---------------------------------------------------------------------------
# M: variety across films, one theme within a film
# ---------------------------------------------------------------------------


@needs_ffmpeg
def test_m_second_film_avoids_the_first_films_tracks(db_session, library, monkeypatch):
    lib, sound = library
    monkeypatch.setattr(ai_config.music_library, "reuse_after_videos", 10)
    case_a, case_b = _case(db_session), _case(db_session)
    a_en = _assign(lib, db_session, _manifest(case_a.id), _script(910101, bridge="tension"))
    assert _codes(a_en) == {"bridge-tension-v1", "sting-tension-v1"}  # config cues
    calls = len(sound.calls)
    # every language of a film hears the same tracks, without new generation
    a_de = _assign(lib, db_session, _manifest(case_a.id, language="de"),
                   _script(910101, bridge="tension"))
    assert _codes(a_de) == _codes(a_en) and len(sound.calls) == calls
    assert all("film theme" in p["selection_reason"] for p in a_de["placements"]
               if p["role"] != "silence")

    # an alternative bridge already exists: film B takes it ...
    alt = lib.new_variant(db_session, "bridge", "tension")
    b = _assign(lib, db_session, _manifest(case_b.id), _script(910102, bridge="tension"))
    by_role = {p["role"]: p for p in b["placements"]}
    assert by_role["music_bridge"]["track_code"] == alt.track_code == "bridge-tension-v2"
    assert "skipped bridge-tension-v1" in by_role["music_bridge"]["selection_reason"]
    # ... and gets a new sting variant, since no unused sting exists
    assert by_role["sting"]["track_code"] == "sting-tension-v2"
    assert "new variant generated" in by_role["sting"]["selection_reason"]
    assert not _codes(b) & _codes(a_en)
    new_prompt = sound.calls[-1][0]
    assert ai_config.music_library.mood_prompts["tension"] in new_prompt
    assert any(style in new_prompt for style in ai_config.music_library.variant_styles)
    # room tone is not music: shared
    assert by_role["silence"]["track_code"] == next(
        p["track_code"] for p in a_en["placements"] if p["role"] == "silence")
    assert db_session.query(MusicTrack).filter_by(kind="bridge", mood="tension").count() == 2


@needs_ffmpeg
def test_m_a_track_returns_after_the_reuse_window(db_session, library, monkeypatch):
    lib, _ = library
    monkeypatch.setattr(ai_config.music_library, "reuse_after_videos", 1)
    monkeypatch.setattr(ai_config.music_library, "max_variants_per_mood", 2)
    case = _case(db_session)

    def film(bp):
        chosen = _assign(lib, db_session, _manifest(case.id), _bridge_only(bp))
        (p,) = chosen["placements"]
        return p["track_code"], p["selection_reason"]

    assert film(910201)[0] == "bridge-tension-v1"
    code, why = film(910202)
    assert code == "bridge-tension-v2" and "new variant" in why
    # one other film later, v1 is free again
    code, why = film(910203)
    assert code == "bridge-tension-v1" and "not used by the last 1 other films" in why
    # a wider window and the variant cap reached: least recently used returns
    monkeypatch.setattr(ai_config.music_library, "reuse_after_videos", 5)
    code, why = film(910204)
    assert code == "bridge-tension-v2"
    assert "REUSED" in why and "least recently used" in why and "bp910202" in why
    assert db_session.query(MusicTrack).filter_by(kind="bridge", mood="tension").count() == 2


def test_m_config_cues_keep_their_generated_files(db_session, library):
    lib, sound = library
    case = _case(db_session)
    # the library already holds the file generated for a config cue
    cue = next(c for c in ai_config.music_library.cues if c.id == "bridge_emotional")
    lib.path_for(cue).parent.mkdir(parents=True)
    lib.path_for(cue).write_bytes(b"generated before the track library")
    # an old mood name still finds the imported cue: emotional → melancholy
    chosen = _assign(lib, db_session, _manifest(case.id), _bridge_only(910301, "emotional"))
    (p,) = chosen["placements"]
    assert p["mood"] == "melancholy" and p["cue_id"] == "bridge_emotional"
    assert p["track_code"] == "bridge-melancholy-v1" and p["path"] == lib.path_for(cue)
    assert sound.calls == [] and chosen["tracks_generated"] == []


def test_film_key_follows_the_blueprint_across_languages(db_session):
    case = _case(db_session)

    def version(lang, struct):
        v = StoryVersion(case_id=case.id, version=1, kind="spoken", language=lang,
                         narrative_angle="{}", story_text="t",
                         narrative_structure=json.dumps(struct))
        db_session.add(v)
        db_session.commit()
        return v

    en, de = version("en", {"blueprint_id": 4242}), version("de", {"blueprint_id": 4242})
    other = version("en", {})
    assert film_key_for(db_session, {}, {"story_version_id": en.id}) == ("bp4242", 4242)
    assert film_key_for(db_session, {}, {"story_version_id": de.id})[0] == "bp4242"
    assert film_key_for(db_session, {}, {"story_version_id": other.id}) == (
        f"sv{other.id}", None)
    assert film_key_for(db_session, {"blueprint_id": 7}, {})[0] == "bp7"


# ---------------------------------------------------------------------------
# audit: MusicUsage
# ---------------------------------------------------------------------------


@needs_ffmpeg
def test_usage_rows_carry_why_and_selection_reason_without_duplicates(db_session, library):
    lib, _ = library
    case = _case(db_session)
    script = _script(910401)
    first = _assign(lib, db_session, _manifest(case.id), script)
    rows = db_session.query(MusicUsage).filter_by(film_key="bp910401").all()
    assert len(rows) == len(first["placements"]) == 3
    by_purpose = {r.purpose: r for r in rows}
    assert set(by_purpose) == {"music_bridge", "silence", "sting"}
    assert by_purpose["silence"].why == "the body is found; silence lets the fact land"
    assert by_purpose["silence"].mood == "neutral"
    assert db_session.get(MusicTrack, by_purpose["silence"].track_id).kind == "room_tone"
    assert by_purpose["music_bridge"].why == "the story moves to the police station"
    assert by_purpose["music_bridge"].mood == "investigation"
    for r in rows:
        assert r.selection_reason and r.case_id == case.id and r.language == "en"
        assert r.beat_id in {"B02", "B03", "B04"}
        assert r.end > r.start and r.production_script_id is None
    # re-mixing the same film and language replaces its rows
    _assign(lib, db_session, _manifest(case.id), script)
    assert db_session.query(MusicUsage).filter_by(film_key="bp910401").count() == 3
    # another language adds its own
    _assign(lib, db_session, _manifest(case.id, language="fa"), script)
    assert db_session.query(MusicUsage).filter_by(film_key="bp910401").count() == 6


def test_music_history_snapshot_is_explicit_and_fingerprintable(db_session, library):
    lib, _ = library
    track = MusicTrack(track_code="history-v1", kind="bridge", mood="danger",
                       variant=1, seconds=4, loop=False, prompt="x",
                       situation="after a danger beat", tags_json='["bridge", "danger"]')
    db_session.add(track)
    db_session.commit()
    db_session.add(MusicUsage(track_id=track.id, case_id=1, film_key="film-a",
                               language="en", purpose="music_bridge", mood="danger"))
    db_session.commit()
    first = music_history_snapshot(db_session, "film-b", 10)
    second = music_history_snapshot(db_session, "film-b", 10)
    assert first == second and "created_at" not in json.dumps(first)
    h1 = input_fingerprint("music_cues", {"history": first}, "music-v1")
    changed = [*first, {"position": 1, "film_key": "film-c", "track_id": 99,
                        "language": "en", "kind": "music_bridge", "mood": "danger"}]
    h2 = input_fingerprint("music_cues", {"history": changed}, "music-v1")
    assert h1 != h2


@needs_ffmpeg
def test_usage_why_falls_back_to_the_stored_audio_plan(db_session, library):
    lib, _ = library
    case = _case(db_session)
    bp_id = 910501
    from tests.factories import make_blueprint
    make_blueprint(db_session, case, id=bp_id)
    db_session.add(AudioPlan(case_id=case.id, blueprint_id=bp_id, version=1, status="valid",
                             plan_json=json.dumps({"beats": [
                                 {"beat_id": "B02", "why": "a change of place",
                                  "after": {"type": "music_bridge"}}]})))
    db_session.commit()
    script = _bridge_only(bp_id)
    script["beat_audio"]["B02"]["after"].pop("why")
    _assign(lib, db_session, _manifest(case.id), script)
    (row,) = db_session.query(MusicUsage).filter_by(film_key=f"bp{bp_id}").all()
    assert row.why == "a change of place"


@needs_ffmpeg
def test_music_api_lists_tracks_with_usage(client, db_session, library):
    lib, _ = library
    case = _case(db_session)
    _assign(lib, db_session, _manifest(case.id), _script(910601, bridge="tension"))
    _assign(lib, db_session, _manifest(case.id, language="de"), _script(910601, bridge="tension"))
    tracks = {t["id"]: t for t in client.get("/api/documentary/music").json()}
    bridge = tracks["bridge-tension-v1"]
    assert bridge["usage_count"] == 2 and bridge["films"] == ["bp910601"]
    assert bridge["last_used_at"] and bridge["generated"] and bridge["cue_id"] == "bridge_tension"
    assert tracks["bridge-mystery-v1"]["usage_count"] == 0
    r = client.get(bridge["url"])
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    # old cue ids still resolve
    assert client.get("/api/documentary/music/bridge_tension/file").status_code == 200
    assert client.get("/api/documentary/music/no-such-track/file").status_code == 404


# ---------------------------------------------------------------------------
# the full mix
# ---------------------------------------------------------------------------


@needs_ffmpeg
def test_mix_reports_tracks_and_reasons(db_session, library, tmp_path):
    import subprocess

    lib, _ = library
    case = _case(db_session)
    out = tmp_path / "v1"
    out.mkdir()
    manifest = _manifest(case.id)
    sr = ai_config.loudness.sample_rate
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    f"sine=frequency=200:duration={manifest['duration_seconds']}"
                    f":sample_rate={sr}",
                    "-ac", "1", "-c:a", "pcm_s16le", str(out / "narration.wav")], check=True)
    result = asyncio.run(DocumentaryMixer(lib).mix(manifest, _script(910701), out))
    assert result["film_key"] == "bp910701" and result["beds"] == 0
    assert result["music_moments"] == 2 and result["silences"] == 1
    for p in result["placements"]:
        assert p["cue_id"] and p["track_code"] and p["selection_reason"]
    assert [r["beat_id"] for r in result["selection_reasons"]] == ["B02", "B03", "B04"]
    assert result["music_characters_paid"] > 0 and result["tracks_generated"]
    assert (out / "documentary.wav").exists()
    # the mixer opened (and closed) its own session: rows are stored
    assert db_session.query(MusicUsage).filter_by(film_key="bp910701").count() == 3


@needs_ffmpeg
def test_select_track_reuses_the_film_theme(db_session, library):
    lib, _ = library
    case = _case(db_session)
    _assign(lib, db_session, _manifest(case.id), _bridge_only(910801, "danger"))
    track, why = select_track(db_session, lib, "bridge", "danger", "bp910801")
    assert track.track_code == "bridge-danger-v1" and "film theme" in why


# ---------------------------------------------------------------------------
# situation text and the owner's source mode
# ---------------------------------------------------------------------------


@pytest.fixture
def source_mode(db_session):
    from app.db.models import AppSetting
    from app.documentary.music import set_music_source_mode

    def drop():
        db_session.query(AppSetting).filter_by(key="music_source").delete()
        db_session.commit()

    drop()
    yield lambda mode: set_music_source_mode(db_session, mode)
    drop()


def test_n_every_track_carries_its_situation_and_tags(db_session, library):
    lib, _ = library
    lib.sync_config_cues(db_session)
    made = lib.new_variant(db_session, "bridge", "danger")
    for t in db_session.query(MusicTrack).all():
        assert t.situation.startswith("Use ") and json.loads(t.tags_json)[:2] == [t.kind, t.mood]
    assert "between two scenes" in made.situation and "real threat" in made.situation
    assert made.style in json.loads(made.tags_json)


def test_n_library_mode_never_generates_and_reports_misses(db_session, library, source_mode):
    lib, sound = library
    case_a, case_b = _case(db_session), _case(db_session)
    _assign(lib, db_session, _manifest(case_a.id), _script(910701, bridge="tension"))
    calls = len(sound.calls)
    source_mode("library")
    b = _assign(lib, db_session, _manifest(case_b.id), _script(910702, bridge="tension"))
    assert len(sound.calls) == calls and b["tracks_generated"] == []
    assert "bridge-tension-v1" in _codes(b)           # reused although film A used it
    assert "from the library" in next(p["selection_reason"] for p in b["placements"]
                                      if p["role"] == "music_bridge")
    c = _assign(lib, db_session, _manifest(case_b.id), _script(910703, bridge="danger"))
    assert len(sound.calls) == calls
    assert [m["mood"] for m in c["library_misses"]] == ["danger"]
    assert not any(p["role"] == "music_bridge" for p in c["placements"])


def test_n_create_if_missing_reuses_the_library_and_generates_only_a_missing_mood(
        db_session, library, source_mode):
    lib, sound = library
    case_a, case_b = _case(db_session), _case(db_session)
    _assign(lib, db_session, _manifest(case_a.id), _script(910711, bridge="tension"))
    source_mode("create_if_missing")
    calls = len(sound.calls)
    b = _assign(lib, db_session, _manifest(case_b.id), _script(910712, bridge="tension"))
    assert len(sound.calls) == calls and "bridge-tension-v1" in _codes(b)
    c = _assign(lib, db_session, _manifest(case_b.id), _script(910713, bridge="danger"))
    assert len(sound.calls) == calls + 1 and "bridge-danger-v1" in _codes(c)


def test_n_music_source_and_situation_api(client, db_session, library, source_mode):
    lib, _ = library
    lib.sync_config_cues(db_session)
    got = client.get("/api/documentary/music/source").json()
    assert got["mode"] == ai_config.music_library.source_mode
    assert client.put("/api/documentary/music/source", json={"mode": "library"}).json() == {"mode": "library"}
    assert client.get("/api/documentary/music/source").json()["mode"] == "library"
    assert client.put("/api/documentary/music/source", json={"mode": "nope"}).status_code == 422
    r = client.patch("/api/documentary/music/bridge-tension-v1",
                     json={"situation": "after a verdict", "tags": ["calm", " slow "]})
    assert r.json() == {"track_code": "bridge-tension-v1", "situation": "after a verdict",
                        "tags": ["calm", "slow"]}
    listed = {t["id"]: t for t in client.get("/api/documentary/music").json()}
    assert listed["bridge-tension-v1"]["situation"] == "after a verdict"
    assert client.patch("/api/documentary/music/none", json={"situation": "x"}).status_code == 404


# ---------------------------------------------------------------------------
# the audio director chooses library tracks by situation
# ---------------------------------------------------------------------------


def _with_after(item: dict, **extra) -> dict:
    item["after"].update(extra)
    return item


def _library(*codes_kinds) -> dict:
    return {code: {"code": code, "kind": kind} for code, kind in codes_kinds}


def _director_raw(**after_extra) -> dict:
    """B02 a bridge with the director's library answer; B04 a sting."""
    return {"beats": [
        _plan_item("B01", "breath", 1.2),
        _with_after({**_plan_item("B02", "music_bridge", 10, mood="tension"), "why": "to the station"},
                    **after_extra),
        _plan_item("B03", "breath", 1.2),
        _with_after({**_plan_item("B04", "sting", 3, mood="tension"), "why": "the alibi falls"},
                    **after_extra.get("sting", {})) if "sting" in after_extra
        else {**_plan_item("B04", "sting", 3, mood="tension"), "why": "the alibi falls"},
        _plan_item("B05", "end"),
    ]}


def _track_adjustments(report) -> list[dict]:
    return [a for a in report["adjustments"] if "track_code" in a]


def _validated(raw, library, monkeypatch):
    monkeypatch.setattr(ai_config.chapters, "enabled", False)
    cfg = ai_config.audio_direction.model_copy(update={
        "min_seconds_between_music_moments": 0.0, "max_music_only_share": 0.9})
    return validate_audio_plan(raw, _bp(), cfg, library=library)


def test_o_a_valid_track_code_is_kept_with_its_reason(monkeypatch):
    plan, rep = _validated(
        _director_raw(track_code="bridge-tension-v1", track_reason="steady, waiting"),
        _library(("bridge-tension-v1", "bridge")), monkeypatch)
    after = plan["beats"][1]["after"]
    assert after["track_code"] == "bridge-tension-v1" and after["track_reason"] == "steady, waiting"
    assert "library_miss" not in after and not _track_adjustments(rep)


def test_o_an_invented_track_code_is_rejected_and_becomes_a_library_miss(monkeypatch):
    plan, rep = _validated(_director_raw(track_code="bridge-tension-v99"),
                           _library(("bridge-tension-v1", "bridge")), monkeypatch)
    after = plan["beats"][1]["after"]
    assert "track_code" not in after
    assert after["library_miss"]["kind"] == "bridge" and after["library_miss"]["mood"] == "tension"
    assert after["library_miss"]["situation"] == "to the station"
    assert {"beat": "B02", "track_code": ["bridge-tension-v99", None],
            "reason": "invented_track_code"} in rep["adjustments"]


def test_o_a_track_of_the_wrong_kind_is_rejected(monkeypatch):
    plan, rep = _validated(_director_raw(track_code="sting-tension-v1"),
                           _library(("sting-tension-v1", "sting")), monkeypatch)
    assert "track_code" not in plan["beats"][1]["after"]
    assert _track_adjustments(rep)[0]["reason"] == "track_kind_does_not_match_the_moment"


def test_o_a_library_miss_is_normalised(monkeypatch):
    plan, _ = _validated(
        _director_raw(library_miss={"kind": "sting", "mood": "Danger", "situation": " a low hit ",
                                    "tags": ["Dark", "dark", " low "]}),
        _library(("bridge-tension-v1", "bridge")), monkeypatch)
    miss = plan["beats"][1]["after"]["library_miss"]
    assert miss == {"kind": "bridge", "mood": "danger", "situation": "a low hit",
                    "tags": ["dark", "low"]}


def test_o_the_same_track_in_neighbouring_moments_needs_continuity(monkeypatch):
    raw = _director_raw(track_code="bridge-tension-v1")
    raw["beats"][3] = _with_after(raw["beats"][3], track_code="bridge-tension-v1")
    raw["beats"][3]["after"]["type"] = "music_bridge"
    plan, rep = _validated(raw, _library(("bridge-tension-v1", "bridge")), monkeypatch)
    assert plan["beats"][1]["after"]["track_code"] == "bridge-tension-v1"
    assert "track_code" not in plan["beats"][3]["after"]
    assert _track_adjustments(rep)[0]["reason"] == "same_track_as_the_previous_moment"
    raw["beats"][3]["after"]["continuity"] = True
    plan, rep = _validated(raw, _library(("bridge-tension-v1", "bridge")), monkeypatch)
    assert plan["beats"][3]["after"]["track_code"] == "bridge-tension-v1" and not _track_adjustments(rep)


def test_o_without_a_library_the_answer_is_dropped(monkeypatch):
    plan, _ = _validated(_director_raw(track_code="bridge-tension-v1"), None, monkeypatch)
    assert "track_code" not in plan["beats"][1]["after"]


def test_o_the_library_block_is_part_of_the_prompt_only_with_a_library():
    assert "MUSIC LIBRARY" not in director_system_prompt()
    with_lib = director_system_prompt(with_library=True)
    assert "# ADDED: music library" in with_lib and "Never invent a track_code" in with_lib
    assert "Return JSON only" in with_lib      # the existing text is kept


def test_o_the_director_sees_only_existing_tracks_capped_and_spread(
        db_session, library, source_mode, monkeypatch):
    from app.documentary.music import director_library

    lib, _ = library
    assert director_library(db_session, lib) == []           # mode create: no library
    source_mode("library")
    lib.sync_config_cues(db_session)
    assert director_library(db_session, lib) == []           # nothing generated yet
    asyncio.run(_make_all(lib, db_session))
    listed = director_library(db_session, lib)
    assert {t["kind"] for t in listed} <= {"bridge", "sting"}   # beds only when allowed
    assert all(set(t) == {"code", "kind", "mood", "situation", "tags", "sec"} for t in listed)
    monkeypatch.setattr(ai_config.audio_direction, "library_max_tracks", 3)
    capped = director_library(db_session, lib)
    assert len(capped) == 3 and len({(t["kind"], t["mood"]) for t in capped}) == 3


async def _make_all(lib, db):
    for t in db.query(MusicTrack).all():
        await lib.ensure_track(db, t)


def _miss_script(blueprint_id, **after) -> dict:
    s = _bridge_only(blueprint_id)
    s["beat_audio"]["B02"]["after"] = {**s["beat_audio"]["B02"]["after"], **after}
    return s


MISS = {"kind": "bridge", "mood": "danger", "situation": "a slow walk toward the crime scene",
        "tags": ["slow", "dread"]}


@needs_ffmpeg
def test_o_mode_create_ignores_the_directors_library_answer(db_session, library, source_mode):
    lib, sound = library
    source_mode("create")
    case = _case(db_session)
    got = _assign(lib, db_session, _manifest(case.id),
                  _miss_script(910801, library_miss=MISS))
    bridge = next(p for p in got["placements"] if p["role"] == "music_bridge")
    assert bridge["mood"] == "tension"                      # the old path: by mood
    assert got["library_misses"] == [] and db_session.query(MusicLibraryMiss).count() == 0


@needs_ffmpeg
def test_o_library_only_chooses_by_situation_and_a_miss_stays_silent(
        db_session, library, source_mode):
    lib, sound = library
    case = _case(db_session)
    _assign(lib, db_session, _manifest(case.id), _bridge_only(910811))   # fills the library
    source_mode("library")
    calls = len(sound.calls)
    case_b = _case(db_session)
    chosen = _assign(lib, db_session, _manifest(case_b.id),
                     _miss_script(910812, track_code="bridge-tension-v1",
                                  track_reason="steady and waiting"))
    bridge = next(p for p in chosen["placements"] if p["role"] == "music_bridge")
    assert bridge["track_code"] == "bridge-tension-v1"
    assert "chosen by the audio director by situation — steady and waiting" in bridge["selection_reason"]

    miss = _assign(lib, db_session, _manifest(case_b.id), _miss_script(910813, library_miss=MISS))
    assert not any(p["role"] == "music_bridge" for p in miss["placements"])
    assert [m["mood"] for m in miss["library_misses"]] == ["danger"]
    assert len(sound.calls) == calls and miss["tracks_generated"] == []
    row = db_session.query(MusicLibraryMiss).one()
    assert (row.kind, row.mood, row.mode, row.track_id) == ("bridge", "danger", "library", None)
    assert row.situation == MISS["situation"] and "slow" in json.loads(row.tags_json)


@needs_ffmpeg
def test_o_create_if_missing_makes_a_track_from_the_miss_once_for_all_languages(
        db_session, library, source_mode, caplog):
    lib, sound = library
    case = _case(db_session)
    _assign(lib, db_session, _manifest(case.id), _bridge_only(910821, mood="danger"))
    source_mode("create_if_missing")
    calls = len(sound.calls)
    case_b = _case(db_session)
    with caplog.at_level("WARNING"):
        en = _assign(lib, db_session, _manifest(case_b.id),
                     _miss_script(910822, library_miss={**MISS, "situation": "danger ahead",
                                                        "tags": []}))
    track = db_session.query(MusicTrack).filter_by(track_code="bridge-danger-v2").one()
    assert en["tracks_generated"] == ["bridge-danger-v2"] and len(sound.calls) == calls + 1
    assert track.situation == "danger ahead" and "danger" in json.loads(track.tags_json)
    assert "danger ahead" in sound.calls[-1][0]
    de = _assign(lib, db_session, _manifest(case_b.id, language="de"),
                 _miss_script(910822, library_miss={**MISS, "situation": "danger ahead", "tags": []}))
    assert de["tracks_generated"] == [] and len(sound.calls) == calls + 1
    assert next(p for p in de["placements"] if p["role"] == "music_bridge")["track_code"] == track.track_code
    assert db_session.query(MusicLibraryMiss).one().track_id == track.id


@needs_ffmpeg
def test_o_a_near_duplicate_new_track_is_logged(db_session, library, source_mode, caplog):
    lib, _ = library
    case = _case(db_session)
    _assign(lib, db_session, _manifest(case.id), _bridge_only(910831, mood="danger"))
    existing = db_session.query(MusicTrack).filter_by(track_code="bridge-danger-v1").one()
    source_mode("create_if_missing")
    with caplog.at_level("WARNING"):
        got = _assign(lib, db_session, _manifest(_case(db_session).id),
                      _miss_script(910832, library_miss={
                          "kind": "bridge", "mood": "danger", "situation": existing.situation,
                          "tags": json.loads(existing.tags_json)}))
    assert any("nearly the same as bridge-danger-v1" in n for n in got["library_notes"])
    assert "nearly the same as bridge-danger-v1" in caplog.text


def test_o_a_track_is_never_saved_without_situation_and_tags(db_session, library):
    lib, _ = library
    track = lib.new_variant(db_session, "bridge", "danger")
    assert track.situation and json.loads(track.tags_json)
    for blank in ({"situation": ""}, {"tags_json": "[]"}):
        db_session.add(MusicTrack(track_code=f"x-{len(blank)}-{list(blank)[0]}", kind="bridge",
                                  mood="danger", variant=9, seconds=4, loop=False, prompt="x",
                                  **{"situation": "s", "tags_json": '["a"]', **blank}))
        with pytest.raises(ValueError, match="situation text and tags are required"):
            db_session.commit()
        db_session.rollback()


def test_o_the_owner_overview_sums_tracks_misses_and_a_traffic_light(
        client, db_session, library, source_mode, monkeypatch):
    from app.documentary.music import record_miss

    lib, _ = library
    lib.sync_config_cues(db_session)
    case = _case(db_session)
    for film in ("f1", "f2"):
        record_miss(db_session, case_id=case.id, film_key=film, beat="B02", kind="bridge",
                    mood="danger", situation=f"walk to the scene {film}", tags=["slow"],
                    mode="library")
    monkeypatch.setitem(ai_config.music_library.enough_targets, "bridge/tension", 3)
    got = client.get("/api/documentary/music/source").json()
    group = {(g["kind"], g["mood"]): g for g in got["groups"]}
    assert group[("bridge", "tension")]["tracks"] == 1 and group[("bridge", "tension")]["light"] == "red"
    assert group[("bridge", "tension")]["never_used"] == 1 and group[("bridge", "mystery")]["light"] is None
    assert got["mode"] == ai_config.music_library.source_mode      # nothing switched by itself
    assert got["misses"] == [{"kind": "bridge", "mood": "danger", "count": 2, "films": ["f1", "f2"],
                              "created": 0, "situations": ["walk to the scene f1",
                                                           "walk to the scene f2"]}]


class _SystemGen:
    """Plan generator that keeps the system prompts it was called with."""

    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    def is_configured(self):
        return True

    async def generate_structured(self, role, system, user):
        import copy

        from app.providers.generation import GenerationResult

        self.calls.append((system, json.loads(user)))
        return copy.deepcopy(self.outputs.pop(0)), GenerationResult(
            text="{}", model="m/audio", provider="fake")


def _run_director(db, monkeypatch, plan):
    from app.agents.audio_plan import AudioDirector
    from app.documentary.blueprint import latest_blueprint
    from test_spoken_audio import _with_blueprint

    case, v = _with_blueprint(db, monkeypatch)
    gen = _SystemGen([plan])
    monkeypatch.setattr("app.agents.audio_plan.get_generation_provider", lambda: gen)
    row = asyncio.run(AudioDirector().create(db, case, latest_blueprint(db, v.id)))
    return gen, row


def test_o_the_director_call_carries_the_library_only_when_the_source_is_not_create(
        db_session, library, source_mode, monkeypatch):
    from test_spoken_audio import _good_plan

    lib, _ = library
    monkeypatch.setattr(ai_config.chapters, "enabled", False)   # cards would turn the sting into a break
    gen, _ = _run_director(db_session, monkeypatch, _good_plan())
    assert "music_library" not in gen.calls[0][1] and "MUSIC LIBRARY" not in gen.calls[0][0]

    source_mode("library")                                   # no track exists as audio yet
    gen, _ = _run_director(db_session, monkeypatch, _good_plan())
    assert gen.calls[0][1]["music_library"] == []
    assert "Never invent a track_code" in gen.calls[0][0]

    asyncio.run(_make_all(lib, db_session))                  # now the tracks exist as audio
    plan = _good_plan()
    plan["beats"][2]["after"].update(track_code="sting-tension-v1", track_reason="open question")
    gen, row = _run_director(db_session, monkeypatch, plan)
    listed = {t["code"] for t in gen.calls[0][1]["music_library"]}
    assert "sting-tension-v1" in listed
    after = {b["beat_id"]: b["after"] for b in json.loads(row.plan_json)["beats"]}
    assert after["B03"]["track_code"] == "sting-tension-v1"
    assert after["B03"]["track_reason"] == "open question"


@needs_ffmpeg
def test_o_the_mix_result_lists_the_library_misses(db_session, library, source_mode, tmp_path):
    import subprocess

    lib, _ = library
    source_mode("library")
    case = _case(db_session)
    manifest = _manifest(case.id)
    sr = ai_config.loudness.sample_rate
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    f"sine=frequency=200:duration={manifest['duration_seconds']}:sample_rate={sr}",
                    "-ac", "1", "-c:a", "pcm_s16le", str(tmp_path / "narration.wav")], check=True)
    result = asyncio.run(DocumentaryMixer(lib).mix(
        manifest, _miss_script(910841, library_miss=MISS), tmp_path))
    assert [(m["kind"], m["mood"], m["after_beat"]) for m in result["library_misses"]
            if m["mood"] == "danger"] == [("bridge", "danger", "B02")]
    assert result["tracks_generated"] == [] and result["music_characters_paid"] == 0


def _narration_with_blocks(stale_ends: dict[str, float] | None = None) -> dict:
    """Five beats as voice blocks (ids name their beat), a word every half second, pauses of 2 s and more after every beat; `stale_ends` are the
    beat span ends a narration re-timed after its voicing would still carry."""
    times = {"B01": (0.0, 10.0), "B02": (12.0, 20.0), "B03": (30.0, 38.0), "B04": (44.0, 52.0), "B05": (54.0, 63.0)}
    blocks = [{"block_id": f"EN_{bid}_g01_01", "start": a, "end": b} for bid, (a, b) in times.items()]
    words = [{"word": "w", "start": round(a + 0.5 * i, 3), "end": round(a + 0.5 * i + 0.4, 3)}
             for _, (a, b) in times.items() for i in range(int((b - a) / 0.5))]
    spans = [{"beat_id": bid, "start": a, "end": (stale_ends or {}).get(bid, b)} for bid, (a, b) in times.items()]
    return {"language": "en", "duration_seconds": 63.0, "timeline": {"beats": spans, "blocks": blocks, "words": words}}


def test_a_narration_re_timed_after_its_voicing_places_its_music_from_the_blocks_not_from_stale_beat_spans():
    from app.documentary import music as M

    stale = _narration_with_blocks({"B03": 31.0, "B04": 45.0})              # the spans end well before the speech does
    ends = {s["beat_id"]: s["end"] for s in M.beat_spans_of(stale)}
    assert ends["B03"] == 38.0 and ends["B04"] == 52.0, "the spans are taken from the voice blocks"
    placed, skipped = M._plan(stale, _script())
    assert {p["role"] for p in placed} >= {"silence", "sting"} and not skipped, "no cue is lost to a gap that only the stale span made short"
    assert [(p["role"], p["start"]) for p in placed] == [(p["role"], p["start"]) for p in M._plan(_narration_with_blocks(), _script())[0]]


def test_spans_that_match_their_voice_blocks_are_left_as_they_are():
    from app.documentary import music as M

    fine = _narration_with_blocks({"B03": 37.5})                              # within the tolerance
    assert M.beat_spans_of(fine) == sorted(fine["timeline"]["beats"], key=lambda b: b["start"])


def test_no_pause_without_narration_is_longer_than_six_seconds_and_every_one_of_them_has_music():
    """Owner, 2026-11-29: a Persian film had 26 s without a word or a note. A gap between two beats is bounded, in every language, and a gap that is not a breath carries music: at most 6 s of
    silence, and (owner order 2026-12-12: the music plays twice as long) at most 12 s of music."""
    from app.core.ai_config import ai_config

    transitions = ai_config.audio_direction.transitions
    assert all(hi <= 12.0 for kind, (lo, hi) in transitions.items() if kind in ("music_bridge", "emotional_moment", "chapter_break", "sting"))
    assert transitions["silence"][1] <= 6.0


def test_the_music_of_a_chapter_break_lasts_twelve_seconds_at_most_in_every_language():
    """The transition music after the cold open fills the break only: the Persian Frankfurt film had 15 s of dead air there, the other films 22 s of music."""
    for language in ("fa", "en", "de"):
        manifest = _manifest(language=language)
        script = _script()
        script["beat_audio"]["B02"]["after"] = {"type": "chapter_break", "seconds": 10.1, "mood": "mystery"}
        places, _ = _plan(manifest, script)
        cue = next(p for p in places if p["after_beat"] == "B02")
        assert cue["role"] == "chapter_break" and cue["duration"] <= ai_config.audio_direction.chapter_break_music_seconds + 1e-6
        bridge = next(p for p in _plan(manifest, _script())[0] if p["after_beat"] == "B02")
        assert bridge["duration"] > 6.0, "a bridge between sections keeps its length"
