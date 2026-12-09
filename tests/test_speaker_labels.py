"""The label of a person who speaks: official title first, the name only when allowed, no withheld name before its act, a descriptor for shared titles, the card's window left free."""

from __future__ import annotations

import pytest

from app.core.ai_config import ai_config
from app.documentary import film_integrity as FI
from app.documentary.speaker_labels import Labeller, LabelMissing, overlays_from

ENTRIES = [{"name": "Sarah Mayhew", "role": "victim", "reveal": 2, "tokens": {"sarah", "mayhew"}}, {"name": "Steven Sansom", "role": "culprit", "reveal": 6, "tokens": {"steven", "sansom"}}]
PEOPLE = {
    "her mother": {"filler_class": "family", "standing": "family"},
    "her father": {"filler_class": "family", "standing": "family"},
    "the man with the dog": {"filler_class": "witness", "standing": "finder"},
    "Detective Inspector Martin Thorpe": {"filler_class": "officer", "standing": "investigator"},
    "the detective tracing her last movements": {"filler_class": "officer", "standing": "investigator"},
    "the detective who read the messages": {"filler_class": "officer", "standing": "investigator"},
    "the officer who examined Sarah's flat": {"filler_class": "officer", "standing": "investigator"},
    "the officer who arrested Sansom": {"filler_class": "officer", "standing": "investigator"},
    "the judge": {"filler_class": "judge", "standing": "judge"},
    "the prosecutor": {"filler_class": "judge", "standing": "prosecutor"},
    "the pathologist who examined her body": {"filler_class": "pathologist", "standing": "specialist"},
}


def labels(act: int) -> dict[str, str]:
    return Labeller("en", ENTRIES, PEOPLE).titles(sorted(PEOPLE), act)


def test_a_relative_is_the_victims_until_the_story_names_the_victim_and_the_finder_gets_a_short_description():
    before, after = labels(1), labels(2)
    assert before["her mother"] == "Victim's mother" and before["her father"] == "Victim's father"
    assert after["her mother"] == "Sarah's mother" and after["her father"] == "Sarah's father"
    assert before["the man with the dog"] == "Passer-by who found the remains"


def test_the_title_comes_first_then_the_name_without_a_colon_and_a_judge_or_prosecutor_has_only_the_title():
    out = labels(3)
    assert out["Detective Inspector Martin Thorpe"] == "Detective Inspector Martin Thorpe"
    assert out["the judge"] == "Judge" and out["the prosecutor"] == "Prosecutor" and out["the pathologist who examined her body"] == "Pathologist"
    assert not any(":" in text or " - " in text for text in out.values())


def test_people_who_share_a_title_are_told_apart_by_at_most_five_words_of_their_own_data_and_a_withheld_name_never_shows_in_them():
    before, after = labels(1), labels(6)
    assert before["the detective tracing her last movements"] == "Detective, tracing her last movements"
    assert before["the detective who read the messages"] == "Detective, read the messages"
    assert all(len(t.split(", ", 1)[1].split()) <= 5 for t in before.values() if ", " in t)
    assert before["the officer who examined Sarah's flat"] == "Police officer, examined the victim's flat"          # the victim is not named yet
    assert before["the officer who arrested Sansom"] == "Police officer, arrested the suspect"
    assert after["the officer who examined Sarah's flat"] == "Police officer, examined Sarah's flat" and after["the officer who arrested Sansom"] == "Police officer, arrested Sansom"


def test_the_gate_fails_a_label_that_says_a_withheld_name_and_every_person_has_a_label():
    out = labels(1)
    assert all(out[role] for role in PEOPLE)
    names = {t: e["reveal"] for e in ENTRIES for t in e["tokens"]}
    assert not any(FI.text_issues(text, 1, names) for text in out.values())
    labeller = Labeller("en", ENTRIES, PEOPLE)
    with pytest.raises(FI.PoirotViolation):
        labeller._checked("Sarah's mother", 1)
    with pytest.raises(LabelMissing, match="no speaker label words"):
        Labeller("xx", ENTRIES, PEOPLE)


def test_one_label_for_the_turns_of_a_person_a_lead_and_a_tail_no_overlap_with_the_next_person_and_the_cards_window_free():
    turns = [(10.0, 20.0, "Victim's mother", "m"), (20.5, 30.0, "Victim's mother", "m"), (31.0, 40.0, "Judge", "j"), (60.0, 70.0, "Judge", "j")]
    out = overlays_from(turns, [(64.0, 66.0)])
    assert [o["text"] for o in out] == ["Victim's mother", "Judge", "Judge", "Judge"]
    assert out[0]["start"] == pytest.approx(9.7) and out[0]["end"] == pytest.approx(30.4)          # one label over both turns, the lead before and the tail after
    assert out[1]["start"] == pytest.approx(30.7) and out[1]["end"] == pytest.approx(40.4)
    assert [(o["start"], o["end"]) for o in out[2:]] == [(pytest.approx(59.7), pytest.approx(64.0)), (pytest.approx(66.0), pytest.approx(70.4))]          # the subscribe card's window is left free


def test_every_configured_language_has_the_words_of_a_label_and_the_overlay_kind_is_drawn_on_the_left_in_the_middle():
    from app.documentary.visuals.typography import overlay

    for language, words in ai_config.audiodrama_settings().film_perspective.speaker_labels.languages.items():
        assert words.kinds and words.plain and words.relation_words and words.owner_unknown, language
    layer = overlay("speaker", "Victim's mother", "en", 1920, 1080)
    box = layer.getbbox()
    assert box is not None and box[0] < 1920 * 0.25 and abs((box[1] + box[3]) / 2 - 540) < 80          # left side, vertically about the middle
