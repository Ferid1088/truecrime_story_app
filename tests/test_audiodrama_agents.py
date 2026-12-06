"""The two model stages: the writer's screenplay must be readable by the program, the director's plan must pass the planner's checks, and both are registered like every agent."""

import asyncio

import pytest
from audiodrama_support import FIXTURE, SAMPLE_PLAN, FakeGen

from app.audiodrama.agents import DirectorError, DramaWriter, InteractionDirector
from app.audiodrama.parser import ScriptParser
from app.audiodrama.source import ActSource, CaseSource
from app.core.ai_config import REQUIRED_ROLES, ai_config
from app.core.prompts import prompt


def test_both_stages_are_agents_with_a_role_a_model_and_a_prompt_file():
    for agent in ("drama_writer", "interaction_director"):
        assert agent in REQUIRED_ROLES and ai_config.agents[agent].role == agent and ai_config.model_for(agent)
        assert prompt(ai_config.agents[agent].prompt).strip()
    assert ai_config.agents["drama_writer"].output == "text" and ai_config.agents["interaction_director"].output == "json"
    assert "street" in prompt("audiodrama/drama_writer") and "No bracketed tags" not in prompt("audiodrama/drama_writer") and "Plain text only" in prompt("audiodrama/drama_writer")


ACT_ONE = FIXTURE.read_text(encoding="utf-8").split("پایانِ بخش اول")[0]
ACT_TWO = """=====================================================================
صحنه ۲ — تماس
=====================================================================

اپراتور  «آروم»
  همونجا بمونید.
"""


def source(**changes):
    acts = [ActSource(id="act1", plan={"id": "act1", "title": "Under the sheet", "open_loops": ["Whose remains?"], "resolved_loops": []}, text="English act one", words=300),
            ActSource(id="act2", plan={"id": "act2", "title": "The name", "open_loops": ["Who did it?"], "resolved_loops": ["Whose remains?"]}, text="English act two", words=100)]
    return CaseSource(case_id=0, plan_id=1, final_id=2, central_question="What lay under the sheet?", last_answer="He did.",
                      withheld_names=[{"name": "Sarah", "role": "victim", "reveal_act": "act2"}], acts=acts, **changes)


VOICES = [{"name": "George", "id": "g" * 20}]


def test_the_screenplay_is_written_act_by_act_from_the_plan_and_each_act_sees_the_questions_still_open():
    gen = FakeGen(screenplay=[ACT_ONE, ACT_TWO])
    text, script = asyncio.run(DramaWriter(gen=gen).write_acts(source(), "fa", {"name": "Bill", "id": "p" * 20}, VOICES, 20))
    first, second = gen.calls[0][1], gen.calls[1][1]
    assert first["first_act"] and not second["first_act"] and second["scene_start"] == 2
    assert first["act_source"] == "English act one" and second["act_source"] == "English act two" and first["withheld_names"][0]["name"] == "Sarah"
    assert [first["target_words"], second["target_words"]] == [2250, 750]                 # 20 minutes of 150 words, shared by the words of the English acts
    assert first["so_far"]["open_questions"] == [] and second["so_far"]["open_questions"] == ["Whose remains?"]
    assert "همونجا بمونید" in text and [s.id for s in script.scenes] == ["S1", "S2"]


def test_an_act_that_the_program_cannot_read_is_asked_for_again_once_with_the_reason():
    gen = FakeGen(screenplay=["nothing to read here", ACT_ONE, ACT_TWO])
    asyncio.run(DramaWriter(gen=gen).write_acts(source(), "fa", {"name": "Bill", "id": "p" * 20}, VOICES, 20))
    assert "your_last_text_could_not_be_read" not in gen.calls[0][1] and "your_last_text_could_not_be_read" in gen.calls[1][1]


def test_an_act_that_stays_unreadable_is_an_error():
    with pytest.raises(DirectorError, match="two tries"):
        asyncio.run(DramaWriter(gen=FakeGen(screenplay="nope")).write_acts(source(), "fa", {}, [], 5))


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


def test_the_source_splits_the_english_final_by_its_act_markers():
    from app.audiodrama.source import split_acts

    assert split_acts("[[ACT:act1]]\nOne.\n\n[[ACT:act2]]\nTwo.") == {"act1": "One.", "act2": "Two."}


def test_the_drama_is_saved_as_a_version_of_the_case_under_the_english_final_it_was_written_from(db_session):
    from app.audiodrama.versions import DRAMA, save_drama
    from app.db.models import Case

    case = Case(canonical_title="Drama case", slug="drama-case", language="en")
    db_session.add(case)
    db_session.commit()
    script = ScriptParser().parse(FIXTURE.read_text(encoding="utf-8"))
    row = save_drama(db_session, case, source(), "the screenplay", script, "fa", {"minutes": 20})
    assert row.kind == DRAMA and row.language == "fa" and row.status == "ready" and row.master_version_id == 2 and row.story_plan_id == 1
    assert row.story_text == "the screenplay" and '"minutes": 20' in row.critic_notes
