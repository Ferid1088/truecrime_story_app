"""One spelling of a case's names per language: the film's name map, without the entries that spell a name like another listed word."""

import json

from test_host import _plan_story

from app.naming import spellings as NS
from app.tags import dossier as D

AR_MAP = {"Sarah Mayhew": "سارة مايو", "May": "مايو", "Sarah": "سارة", "Sutton": "ساتون", "Steven Sansom": "ستيفن سانسوم", "Sansom": "سانسوم"}


def test_a_name_whose_last_word_is_written_like_another_listed_word_is_a_collision():
    assert NS.collisions(AR_MAP) == {"Sarah Mayhew": "May"}          # the bug: the surname Mayhew written as the month May
    assert NS.collisions({**AR_MAP, "Sarah Mayhew": "سارة مايهيو"}) == {}
    assert NS.collisions({"Steven Sansom": "Steven Sansom", "Sansom": "Sansom"}) == {}


def test_the_case_spellings_are_the_adapted_films_map_of_the_cases_names_without_the_collisions(db_session):
    case, master, _ = _plan_story(db_session)
    case.people_json = json.dumps(["Sarah Mayhew (victim)", "Steven Sansom"])
    master.language = "ar"
    master.narrative_structure = json.dumps({"perspective": {"names": AR_MAP}})
    db_session.commit()
    assert NS.for_case(db_session, case, "ar") == {"Sarah": "سارة", "Steven Sansom": "ستيفن سانسوم", "Sansom": "سانسوم"}
    assert NS.for_case(db_session, case, "de") == {}
    assert D.rule_view(db_session, case, "ar")["name_spellings"]["Sansom"] == "سانسوم"
