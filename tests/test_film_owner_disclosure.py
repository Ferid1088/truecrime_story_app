"""The owner's own disclosure line (his story opens with it): the film keeps it as it is and never adds a second one."""

from __future__ import annotations

import asyncio
import json

from test_owner_story import TEXT, Facts, a_case, fact

from app.core.ai_config import ai_config
from app.db.models import StoryVersion
from app.documentary import film_integrity as integrity
from app.services.owner_story import OwnerStory

OWN = "This documentary is based on a real criminal case. Some scenes and dialogues have been reconstructed. Reconstructed voices are AI-generated."


def spoken_of(db, case, master, first_paragraph):
    text = f"{first_paragraph}\n\nThe second paragraph is here."
    struct = {"sections": [{"id": "B01", "words": len(text.split()), "text": text}]}
    row = StoryVersion(case_id=case.id, version=9, kind="spoken", language="en", master_version_id=master.id, narrative_angle="{}", narrative_structure=json.dumps(struct),
                       story_text=text, text_hash="x", status="ready")
    db.add(row)
    db.commit()
    return row


def test_an_owner_story_that_opens_with_a_disclosure_of_its_own_wording_gets_the_apps_standard_one_in_its_place_never_two(db_session):
    case = a_case(db_session)
    master = asyncio.run(OwnerStory(db_session, Facts([fact(1)])).submit(case, "A title", OWN + "\n\n" + TEXT)).version
    assert json.loads(master.critic_notes)["owner_story"]["opening_disclosure"] == OWN
    standard = ai_config.spoken.disclosure["en"]
    for first in (OWN, "This documentary is based on a real criminal case, and some scenes and dialogues have been reconstructed.", "This film tells of a real case. Some scenes were recreated with AI voices."):
        spoken = spoken_of(db_session, case, master, first)
        fixed = integrity.ensure_disclosure(db_session, case, master, spoken, "en")
        assert fixed.story_text == standard + "\n\nThe second paragraph is here." and integrity.disclosure_issues(fixed, "en") == []
    ready = spoken_of(db_session, case, master, standard)
    assert integrity.ensure_disclosure(db_session, case, master, ready, "en").id == ready.id
    assert integrity.disclosure("de") == ai_config.spoken.disclosure["de"]


def test_a_story_without_its_own_disclosure_gets_the_apps_one(db_session):
    case = a_case(db_session)
    master = asyncio.run(OwnerStory(db_session, Facts([fact(1)])).submit(case, "A title", TEXT)).version
    spoken = spoken_of(db_session, case, master, "A man called.")
    fixed = integrity.ensure_disclosure(db_session, case, master, spoken, "en")
    assert fixed.story_text.startswith(ai_config.spoken.disclosure["en"] + "\n\nA man called.")




def test_the_gate_of_the_share_of_the_people_is_the_owner_stories_own_value_only_for_an_owner_story(db_session):
    from app.audiodrama.film_perspective import FilmPerspective

    cfg = ai_config.audiodrama_settings().film_perspective
    assert cfg.owner_story_min_share == 0.39 and cfg.min_share == 0.4 and cfg.target_share == 0.5
    case = a_case(db_session)
    owner = asyncio.run(OwnerStory(db_session, Facts([fact(1)])).submit(case, "A title", TEXT)).version
    plain = StoryVersion(case_id=case.id, version=99, kind="final", language="en", narrative_angle="{}", story_text="x", text_hash="x", status="ready")
    db_session.add(plain)
    db_session.commit()
    gate = FilmPerspective(db_session, case.id)
    asyncio.run(gate.apply(db_session, case, owner, plain, "xx"))
    assert gate.min_share == cfg.owner_story_min_share
    asyncio.run(gate.apply(db_session, case, plain, plain, "xx"))
    assert gate.min_share == cfg.min_share
