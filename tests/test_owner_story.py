"""The owner's own story: stored as the case's approved English final, facts listed from the story alone (one model call), no research or story writing, a per-case film-length ceiling."""

from __future__ import annotations

import asyncio
import json
import uuid

import pytest

from app.autopilot.runner import approved_story
from app.core.ai_config import ai_config
from app.db.models import Case, Fact, StoryVersion
from app.documentary import film_length
from app.providers.generation.base import GenerationResult
from app.services.owner_story import OwnerStory, OwnerStoryError, is_owner_story, owner_story_of
from app.utils import slugify

SENTENCES = [f"On day {n} Frances Crawford walked past the old stone wall at Upper Lockyer and nothing was said." for n in range(1, 130)]
TEXT = "\n\n".join(SENTENCES)


class Facts:
    def __init__(self, facts):
        self.facts, self.calls = facts, []

    async def generate_structured(self, role, system, user, **extra):
        self.calls.append(json.loads(user))
        data = {"facts": self.facts}
        return data, GenerationResult(text=json.dumps(data), model="fake", provider="fake")


def a_case(db):
    title = f"Owner story {uuid.uuid4().hex[:6]}"
    case = Case(canonical_title=title, slug=slugify(title), language="en")
    db.add(case)
    db.commit()
    return case


def fact(sentence_no=1, **more):
    return {"claim": "Frances walked past the wall", "category": "context", "supporting_text": SENTENCES[sentence_no - 1], "people": ["Frances Crawford"], "locations": ["Upper Lockyer"], **more}


def test_the_story_becomes_the_approved_english_final_and_its_facts_come_from_the_story_alone(db_session):
    case = a_case(db_session)
    gen = Facts([fact(1), fact(2, disputed=True, event_date="2024-07-30")])
    done = asyncio.run(OwnerStory(db_session, gen).submit(case, "A title", TEXT, 115))
    row = db_session.get(StoryVersion, done.version.id)
    assert (row.kind, row.language, row.status, row.is_best, row.approved_by) == ("final", "en", "ready", True, "owner") and row.approved_at is not None
    assert is_owner_story(row) and owner_story_of(db_session, case.id).id == row.id and approved_story(db_session, case.id).id == row.id
    notes = json.loads(row.critic_notes)["owner_story"]
    assert notes["source"] == "owner-written" and notes["words"] == len(TEXT.split()) and notes["film_max_minutes"] == 115 and notes["facts"] == 2
    assert len(gen.calls) == 1 and gen.calls[0]["story"] == TEXT                         # one model call, reading the story only
    facts = db_session.query(Fact).filter(Fact.case_id == case.id).order_by(Fact.id).all()
    assert [f.evidence_strength for f in facts] == ["owner_story"] * 2 and facts[1].disputed and facts[1].event_date == "2024-07-30" and facts[0].source_ids_json == "[]"
    assert json.loads(row.narrative_structure)["evidence_fingerprint"]


def test_a_fact_whose_supporting_words_are_not_in_the_story_is_dropped(db_session):
    case = a_case(db_session)
    done = asyncio.run(OwnerStory(db_session, Facts([fact(1), fact(2, supporting_text="Something the story never says.")])).submit(case, "A title", TEXT))
    assert (done.facts, done.dropped_facts) == (1, 1)


def test_a_text_with_a_pasted_artifact_or_too_short_is_refused_and_nothing_is_stored(db_session):
    case = a_case(db_session)
    with pytest.raises(OwnerStoryError, match="pasted artifacts"):
        asyncio.run(OwnerStory(db_session, Facts([fact()])).submit(case, "A title", "under story/" + TEXT))
    with pytest.raises(OwnerStoryError, match="fewer than"):
        asyncio.run(OwnerStory(db_session, Facts([fact()])).submit(case, "A title", "Too short."))
    assert db_session.query(StoryVersion).filter(StoryVersion.case_id == case.id).count() == 0 and db_session.query(Fact).filter(Fact.case_id == case.id).count() == 0


def test_a_case_with_research_facts_does_not_take_an_owner_story(db_session):
    case = a_case(db_session)
    db_session.add(Fact(case_id=case.id, claim="from research", confidence=0.9))
    db_session.commit()
    with pytest.raises(OwnerStoryError, match="before any research"):
        asyncio.run(OwnerStory(db_session, Facts([fact()])).submit(case, "A title", TEXT))


def test_a_second_submission_retires_the_first_and_replaces_its_facts(db_session):
    case = a_case(db_session)
    first = asyncio.run(OwnerStory(db_session, Facts([fact(1)])).submit(case, "A title", TEXT)).version.id
    second = asyncio.run(OwnerStory(db_session, Facts([fact(2), fact(3)])).submit(case, "A title", TEXT)).version.id
    assert db_session.get(StoryVersion, first).status == "retired" and approved_story(db_session, case.id).id == second
    assert db_session.query(Fact).filter(Fact.case_id == case.id).count() == 2


def test_a_case_without_its_own_ceiling_keeps_the_configured_film_length_limit_and_its_target(db_session):
    case = a_case(db_session)
    assert film_length.max_minutes(case) == ai_config.documentary.max_film_minutes
    assert film_length.target_minutes(case) == ai_config.audiodrama_settings().length_fit.target_minutes
    case.film_max_minutes = 115
    margin = ai_config.documentary.max_film_minutes - ai_config.audiodrama_settings().length_fit.target_minutes
    assert film_length.max_minutes(case) == 115 and film_length.target_minutes(case) == 115 - margin


def test_the_route_stores_the_story_and_sets_the_ceiling(client, db_session, monkeypatch):
    from app.api import stories

    async def allowed():
        return {}

    monkeypatch.setattr(stories.deps, "require_generation_authorized", allowed)
    monkeypatch.setattr("app.services.owner_story.get_generation_provider", lambda: Facts([fact(1)]))
    case = a_case(db_session)
    response = client.post(f"/api/cases/{case.id}/story/owner", json={"title": "A title", "text": TEXT, "film_max_minutes": 115})
    assert response.status_code == 201 and response.json()["facts"] == 1
    db_session.refresh(case)
    assert case.film_max_minutes == 115
    assert client.post(f"/api/cases/{case.id}/story/owner", json={"title": "A title", "text": "Too short."}).status_code == 409


def test_the_condense_tool_budget_follows_the_cases_own_ceiling(db_session):
    from app.audiodrama.length_fit import LengthFit

    case = a_case(db_session)
    tool = LengthFit(db_session, case.id)
    default = tool.default_target()
    case.film_max_minutes = ai_config.documentary.max_film_minutes + 70
    db_session.commit()
    assert tool.default_target() == default + 70


def test_the_cast_prompt_tells_the_model_to_keep_the_other_genders_pronouns_out_of_who_and_lived():
    from app.core.prompts import prompt

    assert "never use a pronoun" in prompt("audiodrama/film_cast")


def spoken_of(db, case, master, first_paragraph):
    text = f"{first_paragraph}\n\nThe second paragraph is here."
    struct = {"sections": [{"id": "B01", "words": len(text.split()), "text": text}]}
    row = StoryVersion(case_id=case.id, version=9, kind="spoken", language="en", master_version_id=master.id, narrative_angle="{}", narrative_structure=json.dumps(struct),
                       story_text=text, text_hash="x", status="ready")
    db.add(row)
    db.commit()
    return row




def test_what_was_made_from_a_retired_owner_story_is_archived_not_deleted(db_session):
    case = a_case(db_session)
    first = asyncio.run(OwnerStory(db_session, Facts([fact(1)])).submit(case, "A title", TEXT)).version
    spoken = spoken_of(db_session, case, first, "A man called.")
    asyncio.run(OwnerStory(db_session, Facts([fact(2)])).submit(case, "A title", TEXT))
    assert db_session.get(StoryVersion, spoken.id).status == "archived" and db_session.get(StoryVersion, first.id).status == "retired"
