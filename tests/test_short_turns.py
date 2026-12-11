"""The two Shorts of a film (owner rule 2026-12-09): cut from the film's own takes, the narrator and the people, really different from each other, closed by the narrator's line to the full film and the channel."""

from __future__ import annotations

import json

import pytest

from app.core.ai_config import ai_config
from app.documentary import film_integrity as FI
from app.shortform import turns as TU
from app.shortform import turns_media as TM
from app.shortform.character.settings import settings as character_settings

LANGUAGES = ["en", "de", "ar", "es", "it", "fr", "pt", "tr"]

# four beats of 100 s; in every beat the narrator sets a scene, a person tells what he or she saw in the first person, the narrator goes on
PEOPLE = {1: "Detective", 2: "Victim's mother", 3: "Detective", 4: "Passer-by who found the remains"}
SAID = {
    1: "I found the logbook in the drawer and I noticed the last entry was torn out of it.",
    2: "I lost my daughter that week and I knew nobody would ever tell me the truth about it.",
    3: "I saw a blue car by the river and I heard a door close twice before the engine started.",
    4: "I discovered the bag under the bridge and I was afraid to touch anything near the water.",
}
SETTING = {
    1: ["A man found the harbour office door open and the phone off the hook.", "Nobody at the harbour could say who had locked the office."],
    2: ["Her house was silent and the road outside stayed empty all night.", "The telephone on the wall rang only once and then it stopped."],
    3: ["A farmer by the river road kept a notebook of every car.", "The notebook listed plates, times and the colour of each car."],
    4: ["The river had gone down below the old bridge and a bag lay in the mud.", "Gulls circled over a heap of rope and rusted chain."],
}
AFTER = {
    1: "The drawer was sent to the laboratory the following Monday.",
    2: "She has asked the same question at every anniversary since then.",
    3: "The plate on that blue car was never found in any register.",
    4: "The bag held a coat and a set of keys and nothing else at all.",
}


def film_script(language: str = "en", people: dict[int, str] | None = None) -> dict:
    """The production script of a finished film as the Shorts read it: beats, subtitle cues with real times, the speaker labels, the audio."""
    people = people or PEOPLE
    beats, cues, overlays = [], [], []
    for n in range(1, 5):
        start = (n - 1) * 100.0
        beats.append({"beat_id": f"B{n:02d}", "start": start, "end": start + 100.0})
        t = start + 5
        for line in SETTING[n]:
            cues.append({"start": t, "end": t + 6.0, "text": f"{line} ({language})"})
            t += 8
        t += 2
        first = t
        for part in SAID[n].split(" and "):
            cues.append({"start": t, "end": t + 5.0, "text": part.strip().capitalize() + ("." if not part.endswith(".") else "")})
            t += 6
        overlays.append({"kind": "speaker", "text": people[n], "start": first - 0.3, "end": t - 1 + 0.4})
        cues.append({"start": t + 1, "end": t + 7.0, "text": AFTER[n]})
    return {"beats": beats, "subtitles": cues, "overlays": [{"kind": "label", "text": "Illustration", "start": 1.0, "end": 4.0}, *overlays], "audio": {"path": "film.wav"}, "duration": 400.0}


NO_NAMES: dict[str, int] = {}
ACTS = {f"B{n:02d}": n for n in range(1, 5)}


def _timeline(script: dict | None = None, language: str = "en"):
    return TU.film_timeline(script or film_script(language), language)


def test_a_film_is_read_as_turns_of_the_narrator_and_of_the_people_with_their_labels():
    timeline = _timeline()
    people = [t for t in timeline.turns if t.kind == "character"]
    assert [t.speaker for t in people] == ["Detective", "Victim's mother", "Detective", "Passer-by who found the remains"]
    assert [t.id for t in people] == ["B01:c1", "B02:c1", "B03:c1", "B04:c1"]
    assert all(t.text.startswith("I ") for t in people)
    assert all(t.kind == "narrator" for t in timeline.turns if t.speaker == character_settings().narrator_key)
    assert timeline.turns[0].kind == "narrator" and timeline.has_speakers()


def test_the_pair_uses_the_narrator_and_the_people_and_is_really_different():
    picks = TU.choose(_timeline(), NO_NAMES, ACTS)
    assert [p.key for p in picks] == ["C1", "C2"]
    first, second = picks
    assert first.end < second.start and second.start - first.end >= ai_config.short_form.turns.min_gap_seconds
    assert not set(first.anchors) & set(second.anchors) and first.people != second.people
    timeline = _timeline()
    windows = [TU.window_of(timeline, p.spec(), NO_NAMES, ACTS) for p in picks]
    for turns in windows:
        assert {t.kind for t in turns} == {"narrator", "character"}
    assert not {t.id for t in windows[0]} & {t.id for t in windows[1]}


def test_two_stretches_that_share_words_or_open_alike_are_not_different():
    timeline = _timeline()
    cfg = ai_config.short_form.turns
    candidates, _ = TU.candidates(timeline, NO_NAMES, ACTS)
    same = candidates[0]
    assert TU.different_reasons(same, same, cfg)
    near = next(c for c in candidates if c is not same and c.start < same.end + cfg.min_gap_seconds and c.start > same.end)
    assert any("apart in the film" in r for r in TU.different_reasons(same, near, cfg))


def test_a_film_with_one_moment_only_has_no_pair_and_says_why():
    script = film_script()
    script["beats"] = script["beats"][:1]
    script["subtitles"] = [c for c in script["subtitles"] if c["start"] < 100]
    script["overlays"] = [o for o in script["overlays"] if o["start"] < 100]
    with pytest.raises(TU.NoPair, match="no two of them are really different"):
        TU.choose(_timeline(script), NO_NAMES, {"B01": 1})


def test_a_film_told_by_the_narrator_alone_has_no_pair():
    script = film_script()
    script["overlays"] = []
    with pytest.raises(TU.NoPair):
        TU.choose(_timeline(script), NO_NAMES, ACTS)


def test_the_poirot_rule_holds_for_the_text_and_the_label_of_a_short():
    names = {"harbourmaster": 6}
    script = film_script()
    script["subtitles"][3]["text"] = "I found the harbourmaster in the office."
    timeline = _timeline(script)
    problems = TU.gate_issues(timeline.turns, names, ACTS)
    assert problems and "before act 6" in problems[0]
    picks = TU.choose(timeline, names, ACTS)
    assert all("B01:c1" not in p.anchors for p in picks)
    labelled = film_script(people={**PEOPLE, 3: "Harbourmaster"})
    assert any("Harbourmaster" in p or "harbourmaster" in p for p in TU.gate_issues(_timeline(labelled).turns, names, ACTS))


def test_another_language_is_cut_at_the_same_people_by_the_ids_of_their_turns():
    pick = TU.choose(_timeline(), NO_NAMES, ACTS)[0]
    german = _timeline(language="de")
    turns = TU.window_of(german, pick.spec(), NO_NAMES, ACTS)
    assert {t.id for t in turns if t.kind == "character"} == set(pick.anchors)
    assert any("(de)" in t.text for t in turns if t.kind == "narrator")


def test_the_pair_is_chosen_only_among_runs_whose_turns_the_languages_film_holds():
    timeline = _timeline()
    everything = {t.id for t in timeline.turns if t.kind == "character"}
    used = {i for pick in TU.choose(timeline, NO_NAMES, ACTS) for i in pick.anchors}
    assert used <= everything
    left = everything - {sorted(used)[0]}
    kept, left_out = TU.candidates(timeline, NO_NAMES, ACTS, available=left)
    assert all(t.id in left for c in kept for t in c.characters) and any("the language's film has no first-person turn" in why for why in left_out)


def test_a_film_that_does_not_tell_the_same_people_is_refused_with_the_reason():
    pick = TU.choose(_timeline(), NO_NAMES, ACTS)[0]
    script = film_script("de")
    script["overlays"] = [o for o in script["overlays"] if o.get("text") not in ("Detective",)]
    with pytest.raises(TU.DerivationError, match="no first-person turn"):
        TU.window_of(_timeline(script, "de"), pick.spec(), NO_NAMES, ACTS)


def test_a_stretch_that_is_too_long_in_another_language_loses_its_narrator_turns_before_it_is_refused():
    pick = TU.choose(_timeline(), NO_NAMES, ACTS)[0]
    script = film_script("de")
    for cue in script["subtitles"]:
        cue["start"], cue["end"] = cue["start"] * 1.0, cue["end"] + 1.5          # slower speech: every cue is longer
    turns = TU.window_of(_timeline(script, "de"), pick.spec(), NO_NAMES, ACTS)
    assert turns[-1].end - turns[0].start <= character_settings().seconds.max


def test_every_language_has_its_own_closing_line_that_names_the_channel_once_and_the_full_film():
    for language in LANGUAGES:
        text = TU.closing_text(language)
        assert ai_config.channels[language].name in text and "{" not in text and len(text.split()) >= 10
    assert set(ai_config.short_form.turns.closing) >= set(LANGUAGES)


def test_the_closing_line_names_no_person_so_the_poirot_rule_cannot_be_broken_by_it():
    withheld = {"smith": 6, "jones": 2}
    for language in LANGUAGES:
        assert FI.text_issues(TU.closing_text(language), 0, withheld) == []


def test_the_closing_line_is_cut_into_subtitles_over_the_time_it_is_spoken():
    cues = TM.closing_cues("That is what happened up to here. Subscribe to ClueVera.", 30.0, 36.0)
    assert cues[0]["start"] == 30.0 and cues[-1]["end"] == pytest.approx(36.0, abs=0.01)
    assert all(len(c["text"]) <= 30 for c in cues) and " ".join(c["text"] for c in cues).endswith("ClueVera.")


def test_the_label_of_a_person_is_shown_on_the_shorts_own_clock_and_a_narrator_has_none():
    script = film_script()
    labels = TM.speaker_labels(script, 100.0, 160.0)
    assert labels and all(0 <= l["start"] < l["end"] <= 60 for l in labels) and {l["text"] for l in labels} == {"Victim's mother"}
    assert TM.speaker_labels(script, 5.0, 12.0) == []


def test_the_sound_is_the_films_audio_then_a_pause_then_the_closing_line(tmp_path):
    import subprocess

    from app.core.media_tools import ffmpeg_bin, ffprobe_bin

    film, closing = tmp_path / "film.wav", tmp_path / "closing.wav"
    for path, seconds in ((film, 120), (closing, 4)):
        subprocess.run([ffmpeg_bin(), "-y", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency=330:duration={seconds}", str(path)], check=True)
    seconds, closing_at = TM.cut_audio(film, 30.0, 60.0, closing, tmp_path / "short.m4a")
    gap = ai_config.short_form.turns.closing_gap_seconds
    assert closing_at == pytest.approx(30.0 + gap) and seconds == pytest.approx(30.0 + gap + 4.0, abs=0.1)
    probe = subprocess.run([ffprobe_bin(), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(tmp_path / "short.m4a")], capture_output=True, text=True)
    assert float(probe.stdout) == pytest.approx(seconds, abs=0.3)


def test_the_rule_is_two_shorts_per_film_in_the_config():
    assert ai_config.short_form.production.target_count == 2 == ai_config.short_form.turns.count == character_settings().count
    assert ai_config.creative_pack.clip_keys == ["C1", "C2"]
    assert json.loads(json.dumps(ai_config.short_form.turns.closing))


def test_the_speaker_label_is_burned_into_the_left_middle_of_the_vertical_short_while_a_person_speaks(tmp_path):
    import subprocess

    from PIL import Image, ImageChops

    from app.core.media_tools import ffmpeg_bin
    from app.shortform.export import build_export_package

    picture = tmp_path / "p.jpg"
    Image.new("RGB", (1600, 900), (90, 90, 90)).save(picture)
    audio = tmp_path / "a.m4a"
    subprocess.run([ffmpeg_bin(), "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=300:duration=6", "-c:a", "aac", str(audio)], check=True)
    pictures = [{"path": str(picture), "box": None, "code": "VIS_1"}]
    cues = [{"start": 0.2, "end": 5.5, "text": "a spoken line"}]
    frames = {}
    for name, speakers in (("plain", []), ("labelled", [{"start": 1.0, "end": 4.0, "text": "Victim's mother"}])):
        out = tmp_path / name
        build_export_package(out, language="en", title="T", narration=["a"], duration_seconds=6, audio_source=audio, pictures=pictures, cues=cues, speakers=speakers)
        frame = tmp_path / f"{name}.png"
        subprocess.run([ffmpeg_bin(), "-y", "-v", "error", "-ss", "2", "-i", str(out / "short.mp4"), "-frames:v", "1", str(frame)], check=True)
        frames[name] = Image.open(frame).convert("RGB")
    width, height = frames["plain"].size
    left_middle = (0, round(height * 0.4), round(width * 0.55), round(height * 0.6))
    changed = ImageChops.difference(frames["plain"].crop(left_middle), frames["labelled"].crop(left_middle)).getbbox()
    elsewhere = ImageChops.difference(frames["plain"].crop((0, 0, width, round(height * 0.3))), frames["labelled"].crop((0, 0, width, round(height * 0.3)))).getbbox()
    assert changed is not None and elsewhere is None
