"""The targeted gender repair (owner order 2026-12-10): only the flagged places change, the perspective data stays, the refused rewrite saves nothing, and the audit lists the same places a new adaptation would refuse."""

from __future__ import annotations

import asyncio
import json

import pytest
from test_film_adaptation import ByBeat, english_with_turn, german
from test_film_perspective import ScriptedGen, speakers_of

from app.agents.story import stored_sections
from app.audiodrama.film_adapt import FilmAdaptation
from app.audiodrama.gender_audit import Flag, GenderAudit
from app.audiodrama.gender_repair import GenderRepair, GenderRepairError, changed_words
from app.core.ai_config import ai_config
from app.db.models import StoryVersion
from app.providers.generation.base import GenerationResult

CFG = ai_config.audiodrama_settings()
INTRO = "Erster Absatz: die Nacht war ruhig und die Boote waren draußen. Der Polizist erinnert sich so an die Nacht."
FIXED = "Erster Absatz: die Nacht war ruhig und die Boote waren draußen. Die Polizistin erinnert sich so an die Nacht."


def finished_german_text_about_a_woman(db):
    """A finished German spoken version whose only person is a woman who is still called «der Polizist» (a text made before the gender check existed)."""
    case, master, source = english_with_turn(db)
    full = german(source)
    full["roles"] = {"the keeper": {"title": "der Polizist", "who": "Der Mann, der das Licht betreute und es erlöschen sah."}}
    next(b for b in full["beats"] if b["id"] == "B03")["paragraphs"][0] = INTRO
    version = asyncio.run(FilmAdaptation(db, case.id, ByBeat(full)).adapt(db, case, master, source, "de"))
    struct = json.loads(version.narrative_structure)
    struct["perspective"]["roles"]["der Polizist"]["gender"] = "female"
    version.narrative_structure = json.dumps(struct)
    db.commit()
    return case, master, version


class Fixer(ScriptedGen):
    """Answers the repair calls: a paragraph with the flagged word replaced, titles in the feminine form."""

    def __init__(self, paragraph=None):
        super().__init__([{}])
        self.paragraph = paragraph

    async def generate_structured(self, role, system, user, **extra):
        asked = json.loads(user)
        self.calls.append(asked)
        if asked["task"] == "titles":
            data = {"titles": {t: t.replace("der Polizist", "die Polizistin") for t in asked["titles"]}}
        else:
            data = {"text": self.paragraph if self.paragraph is not None else asked["paragraph"].replace("Der Polizist", "Die Polizistin")}
        return data, GenerationResult(text=json.dumps(data), model="fake", provider="fake")


def test_the_dry_run_lists_the_flagged_place_the_paragraphs_to_touch_and_the_characters(db_session):
    _, _, version = finished_german_text_about_a_woman(db_session)
    plan = GenderRepair(db_session, version.case_id, object()).plan(version)
    assert [(f.beat, f.paragraph, f.word, f.should_be, f.gender, f.kind) for f in plan["flags"]] == [("B03", 1, "polizist", "Polizistin", "female", "role_noun")]
    assert plan["paragraphs"] == [("B03", 1)] and plan["characters"] == len(INTRO) and plan["characters_with_neighbours"] > plan["characters"]
    assert list(plan["titles"]) == ["der Polizist"]


def test_a_repair_changes_only_the_flagged_paragraph_and_the_title_and_keeps_the_perspective_data(db_session):
    case, master, version = finished_german_text_about_a_woman(db_session)
    gen = Fixer()
    saved, changed = asyncio.run(GenderRepair(db_session, case.id, gen).repair(db_session, case, master, version))
    assert changed == [("B03", 1)] and saved.id != version.id and saved.kind == "spoken" and saved.language == "de"
    old, new = {s["id"]: s["text"].split("\n\n") for s in stored_sections(version)}, {s["id"]: s["text"].split("\n\n") for s in stored_sections(saved)}
    assert new["B03"][0].endswith("Die Polizistin erinnert sich so an die Nacht.") and old["B03"][0].endswith("Der Polizist erinnert sich so an die Nacht.")
    assert {k: v for k, v in new.items() if k != "B03"} == {k: v for k, v in old.items() if k != "B03"} and new["B03"][1:] == old["B03"][1:]
    before, after = speakers_of(version), speakers_of(saved)
    assert list(after["roles"]) == ["die Polizistin"] and after["roles"]["die Polizistin"]["gender"] == "female" and after["roles"]["die Polizistin"]["voice_id"] == before["roles"]["der Polizist"]["voice_id"]
    assert after["paragraphs"] == {b: {n: "die Polizistin" for n in rows} for b, rows in before["paragraphs"].items()} and after["turns"] == before["turns"] and after["adapted_from"] == before["adapted_from"]
    assert json.loads(saved.narrative_structure)["gender_repair"]["changed"] == [["B03", 1]]
    assert not GenderAudit(saved, CFG).flags() and not GenderAudit(saved, CFG).wrong_titles()
    assert len([c for c in gen.calls if c["task"] == "paragraph"]) == 1 and gen.calls[0]["flagged"][0]["should_be"] == "Polizistin"


def test_a_text_without_a_disagreement_is_not_touched_and_no_model_is_called(db_session):
    case, master, source = english_with_turn(db_session)
    version = asyncio.run(FilmAdaptation(db_session, case.id, ByBeat(german(source))).adapt(db_session, case, master, source, "de"))
    gen = Fixer()
    same, changed = asyncio.run(GenderRepair(db_session, case.id, gen).repair(db_session, case, master, version))
    assert same.id == version.id and changed == [] and gen.calls == []


@pytest.mark.parametrize("answer,reason", [
    ("Die Polizistin erzählt jetzt etwas ganz anderes über das Meer, die Küste, die Stürme und einen langen Winter in Cornwall.", "words changed"),
    (INTRO.replace("Der Polizist", "Die Polizistin Arlo"), "a name changed"),
    (INTRO, "still in the text"),
])
def test_a_rewrite_a_changed_name_or_an_unchanged_word_is_refused_and_nothing_is_saved(db_session, answer, reason):
    case, master, version = finished_german_text_about_a_woman(db_session)
    gen = Fixer(paragraph=answer)
    count = db_session.query(StoryVersion).count()
    with pytest.raises(GenderRepairError, match=reason):
        asyncio.run(GenderRepair(db_session, case.id, gen).repair(db_session, case, master, version))
    assert db_session.query(StoryVersion).count() == count and len(gen.calls) == CFG.film_adaptation.gender_repair_max_rounds + 1


def test_changed_words_counts_only_what_differs():
    assert changed_words("der Polizist sagte es", "die Polizistin sagte es") == 2 and changed_words("a b c", "a b c") == 0


def test_the_repair_accepts_the_plural_form_of_the_corrected_noun_as_no_changed_name():
    old = "Einer der Arbeiter sprach, er war erschüttert und sagte lange nichts mehr über den Fund am Fluss."
    new = "Eine der Arbeiterinnen sprach, sie war erschüttert und sagte lange nichts mehr über den Fund am Fluss."
    flag = Flag("B14", 2, "die Arbeiterin", "female", "arbeiter", "Arbeiterin", "role_noun")
    repair = GenderRepair.__new__(GenderRepair)
    repair.cfg = CFG
    assert repair._refusals(old, new, [flag]) == []
