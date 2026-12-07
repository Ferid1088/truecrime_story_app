"""The feeling chain: each rule of master design section 7 has a failing and a passing example."""

import pytest

from app.audiodrama.states import State, StateChain, StateRecord
from app.core.ai_config import ai_config

CFG = ai_config.audiodrama_settings()
# These tests are about the step rules: the arc rules (`states.variety`, tested in test_audiodrama_craft.py) are put out of the way.
LAX = CFG.states.variety.model_copy(update={"early_lines": 0, "max_same_delivery_run": 99, "arc_min_lines": 99})
CHAIN = StateChain(CFG.model_copy(update={"states": CFG.states.model_copy(update={"variety": LAX})}))


def rec(line, role, out, phase="after_death", cls="close_family", trigger="", markers=(), seconds=5.0, layer="present"):
    return StateRecord(line=line, role=role, phase=phase, layer=layer, out=out, trigger=trigger, markers=list(markers), seconds=seconds, grief_class=cls)


def check(records, seeds=None):
    CHAIN.link(records, seeds or {})
    return CHAIN.problems(records)


def S(G=0.6, T=0.2, A=0.2, V=0.1):
    return State(G, T, A, V)


def test_a_father_after_the_death_with_joyful_fails_and_with_the_state_delivery_passes():
    hard, _ = check([rec("L1", "father", S(), markers=["joyful"])], {"father": S()})
    assert any("marker joyful" in p for p in hard)
    hard, _ = check([rec("L1", "father", S(), markers=["mourning_quiet"])], {"father": S()})
    assert not hard


def test_grief_never_falls_under_the_floor_of_the_class_after_the_death():
    hard, _ = check([rec("L1", "mother", S(G=0.3))], {"mother": S()})
    assert any("floor" in p for p in hard)
    hard, _ = check([rec("L1", "friend", S(G=0.45), cls="friend")], {"friend": S(G=0.45)})
    assert not hard


def test_grief_before_the_death_fails():
    hard, _ = check([rec("L1", "mother", State(G=0.2), phase="before_death")], {"mother": State()})
    assert any("before the death" in p for p in hard)


def test_crying_without_two_ramp_lines_fails_unless_the_card_names_a_trigger():
    jump = [rec("L1", "mother", S(T=0.2)), rec("L2", "mother", S(T=0.4)), rec("L3", "mother", S(T=0.65))]
    hard, _ = check(jump, {"mother": S(T=0.2)})
    assert not any("ramp" in p for p in hard)                     # 0.2, 0.4, 0.65: a ramp of two rising lines
    jump = [rec("L1", "mother", S(T=0.2)), rec("L2", "mother", S(T=0.45))]
    jump.append(rec("L3", "mother", S(T=0.7)))
    hard, _ = check(jump, {"mother": S(T=0.2)})
    assert not any("ramp" in p for p in hard)
    flip = [rec("L1", "mother", S(T=0.2)), rec("L2", "mother", S(T=0.6))]
    hard, _ = check(flip, {"mother": S(T=0.2)})
    assert any("tears rise" in p for p in hard)
    triggered = [rec("L1", "mother", S(T=0.2)), rec("L2", "mother", S(T=0.65), trigger="the name of the dead")]
    hard, _ = check(triggered, {"mother": S(T=0.2)})
    assert not hard


def test_crying_that_starts_with_no_earlier_lines_and_no_trigger_fails():
    hard, _ = check([rec("L1", "mother", S(T=0.6))], {"mother": S(T=0.45)})
    assert any("ramp" in p for p in hard)


def test_a_state_that_flips_from_tears_to_cheer_within_three_lines_fails():
    rows = [rec("L1", "mother", S(T=0.7, A=0.4)), rec("L2", "mother", State(G=0.0, T=0.4, A=0.3, V=0.5), phase="before_death")]
    hard, _ = check(rows, {"mother": S(T=0.65, A=0.4)})
    assert hard


def test_tears_stay_for_three_lines_after_crying():
    start = {"mother": S(T=0.65, A=0.4)}
    rows = [rec("L1", "mother", S(T=0.52, A=0.4)), rec("L2", "mother", S(T=0.4, A=0.4)), rec("L3", "mother", S(T=0.3, A=0.4))]
    assert not check(rows, start)[0]
    rows = [rec("L1", "mother", S(T=0.65, A=0.4)), rec("L2", "mother", S(T=0.5, A=0.4)), rec("L3", "mother", S(T=0.35, A=0.4)), rec("L4", "mother", S(T=0.2, A=0.4))]
    hard, _ = check(rows, {"mother": S(T=0.65, A=0.4)})
    assert any("within 3 lines of crying" in p for p in hard)


def test_arousal_and_valence_step_limits():
    hard, _ = check([rec("L1", "father", S(A=0.9))], {"father": S(A=0.2)})
    assert any("arousal" in p for p in hard)
    hard, _ = check([rec("L1", "father", S(V=0.5))], {"father": S(V=0.1)})
    assert any("valence" in p for p in hard)


def test_two_peaks_closer_than_40_seconds_warn_and_the_in_of_a_line_is_the_previous_out():
    rows = [rec("L1", "a", S(T=0.7, A=0.5), seconds=10), rec("L2", "b", S(A=0.85), seconds=10, cls="none")]
    _, warn = check(rows, {"a": S(T=0.7, A=0.5), "b": S(A=0.85)})
    assert any("second emotional peak" in w for w in warn)
    rows = [rec("L1", "a", S(T=0.3)), rec("L2", "a", S(T=0.25))]
    CHAIN.link(rows, {"a": S(T=0.2)})
    assert rows[0].in_.T == 0.2 and rows[1].in_ == rows[0].out


def test_a_tempo_jump_between_two_lines_of_a_person_warns_and_fails_by_size():
    quiet, cry, light = State(0.6, 0.2, 0.2, 0.1), State(0.6, 0.7, 0.4, 0.0), State(0.0, 0.0, 0.4, 0.7)
    hard, _ = check([rec("L1", "a", quiet), rec("L2", "a", light, phase="before_death", cls="none")], {"a": quiet})
    assert any("the tempo jumps" in w and "fail above" in w for w in hard)
    mid = State(0.6, 0.2, 0.2, 0.1)
    _, warn = check([rec("L1", "a", mid), rec("L2", "a", State(0.6, 0.35, 0.2, 0.1))], {"a": mid})
    assert not [w for w in warn if "fail above" in w]
    assert CHAIN.speed_of(light, "present") - CHAIN.speed_of(cry, "present") > CFG.states.tempo_step_fail


def test_close_family_lines_after_the_death_must_carry_grief():
    mother = [rec(f"L{i}", "mother", S()) for i in range(10)]
    assert not check(mother, {"mother": S()})[0]


def test_the_state_picks_the_delivery_and_a_past_scene_is_quicker():
    assert CHAIN.delivery_of(S(T=0.7)) == "crying" and CHAIN.delivery_of(S(T=0.35)) == "mourning_trembling"
    assert CHAIN.delivery_of(S(A=0.7)) == "angry_grief" and CHAIN.delivery_of(S()) == "mourning_quiet"
    assert CHAIN.delivery_of(State(0.1, 0.0, 0.3, 0.0)) == "deliberate"                   # a professional after the death keeps a mask
    assert CHAIN.delivery_of(State(0.0, 0.0, 0.2, 0.5)) == "neutral" and CHAIN.delivery_of(State(0.0, 0.0, 0.4, 0.7)) == "joyful"
    assert CHAIN.speed_of(State(0, 0, 0.2, 0.5), "past") == pytest.approx(CHAIN.speed_of(State(0, 0, 0.2, 0.5), "present") + CFG.time_layers.past.tempo_delta)
    assert CFG.performance.deliveries["mourning_quiet"].tag == "grief_quiet" and "calm" not in CFG.performance.deliveries["mourning_quiet"].description


def test_a_card_state_becomes_numbers_with_the_grief_floor_of_the_class():
    assert CFG.states.grief_floor["close_family"] == CHAIN.seed("sad", "close_family", "after_death").G
    assert CHAIN.seed("sad", "close_family", "before_death").G == 0.0
    assert CFG.states.grief_floor["friend"] == CHAIN.seed("neutral", "friend", "after_death").G
