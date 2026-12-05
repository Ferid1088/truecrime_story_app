"""The two model stages: the writer's screenplay must be readable by the program, the director's plan must pass the planner's checks, and both are registered like every agent."""

import asyncio

import pytest
from audiodrama_support import FIXTURE, SAMPLE_PLAN, FakeGen

from app.audiodrama.agents import DirectorError, DramaWriter, InteractionDirector
from app.audiodrama.parser import ScriptParser
from app.core.ai_config import REQUIRED_ROLES, ai_config
from app.core.prompts import prompt


def test_both_stages_are_agents_with_a_role_a_model_and_a_prompt_file():
    for agent in ("drama_writer", "interaction_director"):
        assert agent in REQUIRED_ROLES and ai_config.agents[agent].role == agent and ai_config.model_for(agent)
        assert prompt(ai_config.agents[agent].prompt).strip()
    assert ai_config.agents["drama_writer"].output == "text" and ai_config.agents["interaction_director"].output == "json"
    assert "street" in prompt("audiodrama/drama_writer") and "No bracketed tags" not in prompt("audiodrama/drama_writer") and "Plain text only" in prompt("audiodrama/drama_writer")


def test_the_writers_screenplay_is_parsed_and_an_unreadable_one_is_asked_for_again_once_with_the_reason():
    good = FIXTURE.read_text(encoding="utf-8")
    gen = FakeGen(screenplay=["not a screenplay at all", good])
    text, script = asyncio.run(DramaWriter(gen=gen).write("the story", "fa", {"name": "Bill", "id": "p" * 20}, [{"name": "George", "id": "g" * 20}], 5))
    assert len(script.lines()) == 5 and text == good
    assert "your_last_screenplay_could_not_be_read" not in gen.calls[0][1] and "no cast" in gen.calls[1][1]["your_last_screenplay_could_not_be_read"]
    assert gen.calls[0][1]["traits"] and gen.calls[0][1]["story"] == "the story"


def test_a_screenplay_that_stays_unreadable_is_an_error():
    with pytest.raises(DirectorError, match="two tries"):
        asyncio.run(DramaWriter(gen=FakeGen(screenplay="nope")).write("s", "fa", {}, [], 5))


def script():
    return ScriptParser().parse(FIXTURE.read_text(encoding="utf-8"))


def test_the_directors_answer_becomes_a_plan_with_interactions_sounds_and_traits():
    plan = asyncio.run(InteractionDirector(gen=FakeGen(plan=SAMPLE_PLAN)).direct(script()))
    assert plan.interactions["L004"].type.value == "hard_interruption" and "cuts in" in plan.interactions["L004"].reason
    assert plan.sounds["C001"].role == "bed" and plan.sounds["C001"].until == "scene_end" and plan.sounds["C002"].role == "event"
    assert plan.profiles["اپراتور"]["impulsiveness"] == 0.9


def test_the_director_sees_the_script_as_data_with_ids_and_is_asked_again_with_the_problems_of_a_bad_plan():
    bad = {"interactions": [{"line_id": "L004", "type": "hard_interruption", "reason": ""}], "sounds": SAMPLE_PLAN["sounds"]}
    gen = FakeGen(plan=[bad, SAMPLE_PLAN])
    plan = asyncio.run(InteractionDirector(gen=gen).direct(script()))
    first, second = gen.calls[0][1], gen.calls[1][1]
    assert [i["id"] for i in first["items"] if i["type"] == "line"] == ["L001", "L002", "L003", "L004", "L005"]
    assert "your_last_plan_had_these_problems_fix_them" not in first and any("no reason" in p for p in second["your_last_plan_had_these_problems_fix_them"])
    assert plan.interactions["L004"].reason


def test_a_director_who_keeps_giving_a_bad_plan_is_an_error_naming_the_problem():
    bad = {"interactions": [], "sounds": []}
    with pytest.raises(DirectorError, match="no sound given"):
        asyncio.run(InteractionDirector(gen=FakeGen(plan=bad)).direct(script()))
