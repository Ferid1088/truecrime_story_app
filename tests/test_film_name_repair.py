"""The name repair: a name written like another word is corrected only where the wrong spelling stands, the name map and the perspective data follow, and the voice stage can reuse the unchanged paragraphs."""

from __future__ import annotations

import asyncio
import json

from test_film_adaptation import ByBeat, english_with_turn, german
from test_film_perspective import speakers_of

from app.agents.story import stored_sections
from app.audiodrama.film_adapt import FilmAdaptation
from app.audiodrama.name_repair import NameRepair
from app.documentary.spoken_lineage import parent_id


def adapted(db):
    case, master, source = english_with_turn(db)
    return case, master, asyncio.run(FilmAdaptation(db, case.id, ByBeat(german(source))).adapt(db, case, master, source, "de"))


def test_only_the_paragraphs_with_the_wrong_name_change_and_the_name_map_and_lineage_follow(db_session):
    case, master, version = adapted(db_session)
    saved, changed = NameRepair("Arlo", "Arlo", "Harlo").repair(db_session, case, master, version)
    old, new = {s["id"]: s["text"].split("\n\n") for s in stored_sections(version)}, {s["id"]: s["text"].split("\n\n") for s in stored_sections(saved)}
    assert changed and saved.id != version.id and parent_id(saved) == version.id
    for beat, rows in new.items():
        for number, text in enumerate(rows, 1):
            assert (text == old[beat][number - 1]) == ((beat, number) not in changed) and ("Arlo" not in text)
    assert json.loads(saved.narrative_structure)["perspective"]["names"]["Arlo"] == "Harlo"
    assert speakers_of(saved)["paragraphs"] == speakers_of(version)["paragraphs"] and speakers_of(saved)["turns"] == speakers_of(version)["turns"]


def test_a_text_that_already_has_the_right_spelling_is_not_touched(db_session):
    case, master, version = adapted(db_session)
    same, changed = NameRepair("Arlo", "Zzz", "Arlo").repair(db_session, case, master, version)
    assert same.id == version.id and changed == []

