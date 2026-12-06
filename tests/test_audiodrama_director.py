"""The Director makes the cast plan once and the cards act by act, the plan review sends hard findings back to the same Director, and a plan that stays refused is an alarm."""

import asyncio
import copy
import json

import pytest
from audiodrama_plan_support import good_cards, good_cast, good_source, install_pool

from app.audiodrama.agents import DirectorError
from app.audiodrama.director import Director
from app.core.ai_config import ai_config
from app.core.prompts import prompt
from app.providers.generation.base import GenerationResult


class ScriptedGen:
    """Answers each Director task with the next prepared JSON; the reviewer and the verifier find nothing."""

    def __init__(self, cast, cards_by_act):
        self.cast, self.cards, self.calls = cast, {k: list(v) for k, v in cards_by_act.items()}, []

    async def generate_structured(self, role, system, user, **extra):
        payload = json.loads(user)
        self.calls.append((role, payload))
        if payload.get("task") == "cast_plan":
            data = self.cast
        elif payload.get("task") == "scene_cards":
            queue = self.cards[payload["act"]["id"]]
            data = {"cards": queue.pop(0) if len(queue) > 1 else queue[0]}
        elif "anchors" in system and "verify" in system.lower():
            data = {"anchors": [], "claims": []}
        else:
            data = {"findings": []}
        return data, GenerationResult(text=json.dumps(data), model="fake", provider="fake")


@pytest.fixture(autouse=True)
def pool(monkeypatch):
    install_pool(monkeypatch)


def run(gen):
    return asyncio.run(Director(gen=gen).plan(good_source(), "xx"))


def acts(cards):
    return {"act1": [cards[:2]], "act2": [cards[2:]]}


def test_the_director_is_an_agent_with_the_writer_role_and_a_prompt_file():
    agent = ai_config.agents["audiodrama_director"]
    assert agent.role == "drama_writer" and ai_config.model_for("drama_writer") == "gpt-6.1-sol" and "Poirot" in prompt(agent.prompt)
    assert ai_config.model_for(ai_config.agents["audiodrama_plan_reviewer"].role) == "claude-sonnet-5-5"


def test_a_valid_plan_passes_with_one_call_per_task_and_each_act_sees_the_cards_so_far():
    gen = ScriptedGen(good_cast(), acts(good_cards()))
    result = run(gen)
    tasks = [p.get("task") for _, p in gen.calls if p.get("task")]
    assert tasks == ["cast_plan", "scene_cards", "scene_cards"] and [c.id for c in result.cards] == ["act1-1", "act1-2", "act2-1"]
    second = [p for _, p in gen.calls if p.get("task") == "scene_cards"][1]
    assert [c["id"] for c in second["cards_so_far"]] == ["act1-1", "act1-2"] and second["act"]["sentences"][0]["id"] == "act2.s1"
    assert not result.casting.unresolved and result.rounds == 0


def test_the_director_is_told_the_pool_and_the_rules():
    gen = ScriptedGen(good_cast(), acts(good_cards()))
    run(gen)
    first = gen.calls[0][1]
    assert first["voices_per_gender"] == {"female": 2, "male": 4} and first["rules"]["court"]["gavel_allowed"] is True and "courtroom" in first["locations"]


def test_a_hard_finding_goes_back_to_the_director_with_the_card_id_and_is_repaired():
    broken = copy.deepcopy(good_cards())
    broken[0]["place_anchor"] = {"text": "", "words": []}
    cards = {"act1": [broken[:2], good_cards()[:2]], "act2": [good_cards()[2:]]}
    gen = ScriptedGen(good_cast(), cards)
    result = run(gen)
    repairs = [p for _, p in gen.calls if p.get("your_last_answer_was_refused_fix_this") and p.get("task") == "scene_cards"]
    assert len(repairs) == 1 and "act1-1 place_anchor" in repairs[0]["your_last_answer_was_refused_fix_this"][0] and result.rounds == 1
    assert result.cards[0].place_anchor


def test_a_plan_with_a_hard_finding_after_the_fix_rounds_is_refused():
    broken = copy.deepcopy(good_cards())
    broken[0]["place_anchor"] = {"text": "", "words": []}
    gen = ScriptedGen(good_cast(), {"act1": [broken[:2]], "act2": [good_cards()[2:]]})
    with pytest.raises(DirectorError, match="place_anchor"):
        run(gen)
    assert len([1 for _, p in gen.calls if p.get("task") == "scene_cards"]) == 2 + ai_config.audiodrama_settings().checks.max_fix_rounds


def test_an_answer_the_program_cannot_read_is_asked_for_again_with_the_problem():
    bad = {"roles": [{"role": "x"}]}
    gen = ScriptedGen(bad, acts(good_cards()))
    with pytest.raises(DirectorError, match="could not be read"):
        run(gen)
    assert any("your_last_answer_was_refused_fix_this" in p for _, p in gen.calls[1:3])


def test_the_plan_is_saved_and_read_back(tmp_path):
    from app.audiodrama.director import load_plan
    result = run(ScriptedGen(good_cast(), acts(good_cards())))
    result.save(tmp_path)
    cast, cards, _, _ = load_plan(tmp_path, ai_config.audiodrama_settings())
    assert [c.id for c in cards] == ["act1-1", "act1-2", "act2-1"] and "mother" in cast.names()


def test_a_refused_plan_keeps_the_directors_answers_and_a_later_run_does_not_pay_for_them_again(tmp_path):
    broken = copy.deepcopy(good_cards())
    broken[0]["place_anchor"] = {"text": "", "words": []}
    gen = ScriptedGen(good_cast(), {"act1": [broken[:2]], "act2": [good_cards()[2:]]})
    with pytest.raises(DirectorError):
        asyncio.run(Director(gen=gen).plan(good_source(), "xx", checkpoint=tmp_path))
    assert (tmp_path / "checkpoint_cast.json").exists() and (tmp_path / "checkpoint_cards_act1.json").exists()
    again = ScriptedGen(good_cast(), {"act1": [good_cards()[:2]], "act2": [good_cards()[2:]]})
    result = asyncio.run(Director(gen=again).plan(good_source(), "xx", checkpoint=tmp_path))
    tasks = [p.get("task") for _, p in again.calls if p.get("task")]
    assert tasks == ["scene_cards"] and result.rounds == 1 and result.cards[0].place_anchor


def test_two_adjacent_cards_of_one_place_and_the_same_people_that_the_director_does_not_merge_are_merged_by_the_program():
    rows = good_cards()
    twin = copy.deepcopy(rows[0])
    twin.update(id="act1-2", title="the same office again")
    twin["anchors"][0].update(id="act1-2.a1", refs=["act1.s2"])
    twin["characters"] = [{**p, "first_appearance": False, "exit_state": "worried"} for p in twin["characters"]]
    gen = ScriptedGen(good_cast(), {"act1": [[rows[0], twin]], "act2": [rows[2:]]})
    result = run(gen)
    first = result.cards[0]
    assert [c.id for c in result.cards] == ["act1-1", "act2-1"] and first.merged[0] == "the same office again"
    assert [a.id for a in first.anchors] == ["act1-1.a1", "act1-2.a1"] and first.words_target == 500
