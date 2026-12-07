"""The timing of who comes in when: ranges from config, moved by the characters' traits, deterministic, and a plan is checked before anything is voiced."""

import pytest
from audiodrama_support import FIXTURE

from app.audiodrama.models import Character, DramaPlan, Interaction, Line
from app.audiodrama.parser import ScriptParser
from app.audiodrama.planner import InteractionPlanner
from app.audiodrama.vocab import TRAITS, InteractionType
from app.core.ai_config import ai_config

CFG = ai_config.audiodrama_settings()


def character(**traits) -> Character:
    return Character(key="x", voice_id="v" * 20, profile=CFG.profile_of(traits))


def amount(kind, entering, holder=None, line_id="L002", **extra):
    interaction = Interaction("L002", InteractionType(kind), "because", **extra)
    return InteractionPlanner().amount(interaction, entering, holder or character(), Line(line_id, "x", "t"))


def test_config_has_every_kind_and_every_trait_with_the_papers_ranges():
    assert set(CFG.timings) == {t.value for t in InteractionType} and set(CFG.default_profile) == set(TRAITS) and len(TRAITS) == 14
    assert (CFG.timings["hard_interruption"].min_s, CFG.timings["hard_interruption"].max_s) == (0.08, 0.35)
    assert (CFG.timings["competitive_overlap"].min_s, CFG.timings["competitive_overlap"].max_s) == (0.2, 0.7)
    assert (CFG.timings["meaningful_silence"].min_s, CFG.timings["meaningful_silence"].max_s) == (1.0, 4.0)
    assert CFG.timings["immediate_reaction"].mode == "gap" and CFG.timings["cooperative_overlap"].mode == "overlap"


@pytest.mark.parametrize("kind", [t.value for t in InteractionType])
def test_every_amount_stays_inside_the_range_of_its_kind(kind):
    timing = CFG.timings[kind]
    for traits in ({t: 0.0 for t in TRAITS}, {t: 1.0 for t in TRAITS}, {}):
        assert timing.min_s <= amount(kind, character(**traits), character(**traits)) <= timing.max_s


def test_an_impulsive_interrupter_overlaps_longer_than_a_patient_one_and_a_dominant_holder_makes_it_longer():
    eager = character(interruption_tendency=1, impulsiveness=1, conversational_assertiveness=1)
    calm = character(interruption_tendency=0, impulsiveness=0, conversational_assertiveness=0)
    assert amount("hard_interruption", eager) > amount("hard_interruption", calm) + 0.15
    assert amount("hard_interruption", eager, character(conversational_dominance=1)) > amount("hard_interruption", eager, character(conversational_dominance=0))


def test_a_slow_responder_waits_longer_and_a_higher_intensity_moves_the_point():
    assert amount("delayed_reaction", character(response_latency=1)) > amount("delayed_reaction", character(response_latency=0))
    interaction = Interaction("L002", InteractionType.HARD_INTERRUPTION, "r")
    planner, hot, cold = InteractionPlanner(), Line("L002", "x", "t", intensity=1.0), Line("L002", "x", "t", intensity=0.0)
    assert planner.amount(interaction, character(), character(), hot) > planner.amount(interaction, character(), character(), cold)


def test_the_same_script_always_gets_the_same_numbers_and_another_line_another_offset():
    assert amount("hard_interruption", character()) == amount("hard_interruption", character())
    assert amount("hard_interruption", character(), line_id="L002") != amount("hard_interruption", character(), line_id="L007")


def test_an_amount_from_a_repair_replaces_the_traits_but_stays_in_the_range():
    assert amount("hard_interruption", character(), amount_s=0.33) == 0.33
    assert amount("hard_interruption", character(), amount_s=9.0) == CFG.timings["hard_interruption"].max_s


def script():
    return ScriptParser().parse(FIXTURE.read_text(encoding="utf-8"))


def plan_with(**interactions):
    return DramaPlan(interactions={k: Interaction(k, InteractionType(t), r, trigger_text=trig) for k, (t, r, trig) in interactions.items()})


def test_a_plan_with_a_reason_for_an_interruption_of_an_unfinished_line_is_clean():
    assert InteractionPlanner().validate(script(), plan_with(L004=("hard_interruption", "cuts in on the caller", None))) == []


def test_a_plan_without_reason_unknown_line_or_first_line_is_refused():
    planner = InteractionPlanner()
    problems = planner.validate(script(), plan_with(L004=("hard_interruption", " ", None), L099=("normal_turn", "r", None), L001=("normal_turn", "r", None)))
    assert any("L004" in p and "no reason" in p for p in problems)
    assert any("L099" in p and "no such line" in p for p in problems)
    assert any("L001" in p and "follows nobody" in p for p in problems)


def test_interrupting_a_finished_line_a_backchannel_without_a_word_and_a_cue_between_are_refused():
    problems = InteractionPlanner().validate(script(), plan_with(
        L003=("hard_interruption", "r", None), L002=("backchannel", "r", None), L005=("soft_interruption", "r", "ورقه")))
    assert any("L003" in p and "unfinished" in p for p in problems)      # L002 is told to a finished line (L001), no trigger
    assert any("L002" in p and "backchannel" in p for p in problems)
    assert any("L005" in p and "cue stands between" in p for p in problems)


def test_too_many_special_turns_are_refused():
    lines = script().lines()[1:]
    plan = DramaPlan(interactions={line.id: Interaction(line.id, InteractionType.IMMEDIATE_REACTION, "r") for line in lines})
    assert any("too many" in p for p in InteractionPlanner().validate(script(), plan))


def test_a_line_cut_off_by_a_dash_must_be_followed_by_a_voice_that_cuts_in():
    from app.audiodrama.models import DramaPlan

    script = ScriptParser().parse(FIXTURE.read_text(encoding="utf-8"))
    problems = InteractionPlanner().validate(script, DramaPlan())
    assert any("L004" in p and "cut off with a dash" in p for p in problems)
