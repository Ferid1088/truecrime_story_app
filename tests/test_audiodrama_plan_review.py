"""The deterministic plan checks (master design section 5): each rule has a plan that breaks it and the plan that passes."""

import copy

import pytest
from audiodrama_plan_support import CFG, good_cards, good_cast, good_source, install_pool, parsed

from app.audiodrama.plan_review import HARD, WARN, PlanChecker


@pytest.fixture(autouse=True)
def pool(monkeypatch):
    install_pool(monkeypatch)


def run(cast=None, cards=None, source=None):
    cast_p, cards_p = parsed(cast, cards)
    return PlanChecker(CFG, "xx").check(cast_p, cards_p, source or good_source())


def hard_rules(findings):
    return {f.rule for f in findings if f.severity == HARD}


def with_card(index, **changes):
    cards = good_cards()
    cards[index].update(changes)
    return cards


def test_the_good_plan_has_no_hard_finding():
    assert hard_rules(run()) == set()


def test_a_card_without_a_place_anchor_fails():
    assert "place_anchor" in hard_rules(run(cards=with_card(0, place_anchor={"text": "", "words": []})))


def test_more_than_four_speaking_voices_fails():
    people = [{**good_cards()[0]["characters"][0], "role": r} for r in ("detective", "officer", "mother", "father", "clerk")]
    assert "voices" in hard_rules(run(cards=with_card(0, characters=people)))


def test_a_played_scene_without_a_new_anchor_or_state_change_fails():
    cards = with_card(0, state_change="", anchors=[])
    assert "new_anchor" in hard_rules(run(cards=cards))


def test_the_same_fact_in_two_cards_fails_unless_marked_callback():
    cards = good_cards()
    cards[1]["anchors"][0]["refs"] = ["act1.s1"]
    assert "repeated_fact" in hard_rules(run(cards=cards))
    cards[1]["anchors"][0]["callback"] = True
    assert "repeated_fact" not in hard_rules(run(cards=cards))


def test_an_act_one_card_with_the_victims_name_fails_the_poirot_rule():
    findings = run(cards=with_card(0, title="Zed Quill at the office"))
    assert "withhold" in hard_rules(findings)
    findings = run(cards=with_card(0, title="zedquill at the office"))
    assert "withhold" in hard_rules(findings)


def test_a_past_card_with_grief_fails():
    cards = good_cards()
    cards[2]["characters"][0]["exit_state"] = "sad"
    assert "past_grief" in hard_rules(run(cards=cards))


def test_a_ladder_jump_of_two_steps_needs_a_declared_time_gap():
    cards = good_cards()
    cards.append(copy.deepcopy(cards[1]))
    cards[3].update(id="act2-2", act="act2", location="street_day", ambience={"spots": ["car_pass", "door_car", "footsteps_pavement"], "recurring_sound": "x"})
    cards[3]["anchors"][0].update(id="act2-2.a1", refs=["act2.s2"])
    cards[3]["characters"] = [cards[3]["characters"][0]]
    cards[3]["characters"][0]["entry_state"] = "sad"
    cards[3]["transition_in"] = {"type": "to_present", "motif": "present"}
    cards[3]["narrator_line"] = "سه هفته بعد"
    cards[2]["characters"][0]["exit_state"] = "neutral"
    cards[2]["time_gap"] = True
    cards[3]["time_gap"] = False
    cards[1]["characters"][0]["exit_state"] = "sad"
    findings = run(cards=cards)
    assert "ladder" in hard_rules(findings)
    cards[3]["time_gap"] = True
    assert "ladder" not in hard_rules(run(cards=cards))


def test_a_time_layer_change_without_its_transition_fails():
    assert "transition" in hard_rules(run(cards=with_card(2, transition_in={"type": "none", "motif": ""})))


def test_two_time_jumps_closer_than_90_seconds_fail():
    cards = good_cards()
    cards[1].update(words_target=20)
    cards[0].update(words_target=20)
    cards[1].update(time_layer="past", phase="before_death", transition_in={"type": "to_past", "motif": "past"}, time_gap=True, narrator_line="سه هفته قبل")
    cards[1]["characters"] = [{**cards[1]["characters"][0], "entry_state": "neutral", "peak": "neutral", "exit_state": "neutral"}, {**cards[1]["characters"][1], "entry_state": "neutral", "peak": "neutral", "exit_state": "neutral"}]
    cards[2].update(time_layer="present", phase="after_death", transition_in={"type": "to_present", "motif": "present"}, narrator_line="سه هفته بعد")
    cards[2]["characters"] = [{**p, "entry_state": "sad", "peak": "sad", "exit_state": "sad"} for p in cards[2]["characters"]]
    cards[2]["characters"][0]["grief_class"] = cards[2]["characters"][1]["grief_class"] = "close_family"
    assert "jump_spacing" in hard_rules(run(cards=cards))


def test_runtime_over_target_warns_not_refuses():
    cards = [copy.deepcopy(c) for c in good_cards()]
    for c in cards:
        c["words_target"] = 450 * 5
    findings = run(cards=cards)
    over = [f for f in findings if f.rule == "runtime_over_target"]
    assert over and over[0].severity == WARN
    assert "runtime_over_target" not in hard_rules(findings)


def test_a_scene_under_75_seconds_only_warns():
    findings = run(cards=with_card(0, words_target=60))
    short = [f for f in findings if f.rule == "scene_short"]
    assert short and short[0].severity == WARN and "scene_short" not in hard_rules(findings)


def test_a_walla_voice_that_speaks_in_the_scene_fails():
    walla = [{"role": "detective", "text": "x", "perspective": "far"}, {"role": "clerk", "text": "y", "perspective": "far"}]
    assert "entry_walla" in hard_rules(run(cards=with_card(0, entry_walla=walla)))


def test_a_first_appearance_introduced_by_someone_not_in_the_scene_fails():
    cast = good_cast()
    cast["roles"][0]["introduction"]["by"] = "father"
    assert "introduction" in hard_rules(run(cast=cast))


def test_a_court_card_has_three_movements_a_gavel_and_sourced_anchors(monkeypatch):
    monkeypatch.setattr(CFG.court, "gavel_allowed", False)
    cast = good_cast()
    for name, fn, gender, age in (("usher", "usher", "male", "young"), ("judge", "judge", "female", "middle_aged"), ("prosecutor", "prosecutor", "male", "middle_aged"), ("counsel", "defence", "male", "old"), ("clerk2", "clerk", "male", "old")):
        cast["roles"].append({**cast["roles"][0], "role": name, "function": fn, "gender": gender, "age_band": age, "kind": "minor", "first_scene": "act2-2"})
    cast["roles"][-1]["gender"], cast["roles"][-1]["age_band"] = "male", "young"
    people = [{**good_cards()[0]["characters"][0], "role": r} for r in ("usher", "judge", "prosecutor", "counsel", "clerk2")]
    base = dict(function="court", location="courtroom", characters=people, ambience={"spots": ["door_heavy", "bench_creak", "papers"], "recurring_sound": "hall"}, movements=["entry", "argument", "judgement"], words_target=600)
    cards = good_cards()
    court = copy.deepcopy(cards[0])
    court.update(id="act2-2", act="act2", **base)
    court["anchors"] = [{**court["anchors"][0], "id": f"act2-2.a{i}", "refs": [f"act2.s{i}"], "spoken_by": "judge"} for i in (1, 2, 3)]
    court["entry_walla"] = [{"role": "clerk", "text": "x", "perspective": "far"}, {"role": "clerk", "text": "y", "perspective": "far"}]
    court["characters"][0]["first_appearance"] = False
    cards.append(court)
    base = run(cast=cast, cards=cards)
    assert "court" not in hard_rules(base), [str(f) for f in base if f.rule == "court"]
    cards[3]["movements"] = ["entry", "judgement"]
    assert "court" in hard_rules(run(cast=cast, cards=cards))
    cards[3]["movements"] = ["entry", "argument", "judgement"]
    cards[3]["ambience"]["recurring_sound"] = "a wooden gavel"
    assert "court" in hard_rules(run(cast=cast, cards=cards))
    monkeypatch.setattr(CFG.court, "gavel_allowed", True)
    assert "court" in hard_rules(run(cast=cast, cards=cards))
    cards[3]["ambience"]["spots"] = ["gavel", "bench_creak", "papers"]
    cards[3]["ambience"]["recurring_sound"] = "hall murmur"
    assert "court" not in hard_rules(run(cast=cast, cards=cards))


def test_the_image_expert_pattern_a_court_scene_of_colour_only_fails(monkeypatch):
    monkeypatch.setattr(CFG.court, "gavel_allowed", False)
    cards = with_card(0, function="court", movements=["a", "b", "c"])
    for a in cards[0]["anchors"]:
        a["cls"] = "colour"
    assert "court" in hard_rules(run(cards=cards))


def test_a_bridge_that_repeats_a_played_scene_fails_and_a_long_narrator_line_fails():
    bridge = {"id": "act1-3", "act": "act1", "tier": "C", "function": "bridge", "characters": [], "location": "", "time_layer": "present", "phase": "after_death", "words_target": 0, "ending_type": "button",
              "transition_in": {"type": "none", "motif": ""}, "narrator_line": "It happened.", "anchors": [{"id": "b1", "claim": "c", "cls": "sourced", "refs": ["act1.s2"], "keywords": [], "spoken_by": "narrator"}]}
    cards = good_cards()
    cards.insert(2, bridge)
    assert "narrator_repeats_scene" in hard_rules(run(cards=cards)) or "repeated_fact" in hard_rules(run(cards=cards))
    bridge["narrator_line"] = " ".join(["word"] * 40) + "."
    assert "bridge" in hard_rules(run(cards=cards))


def test_a_speaking_child_fails():
    cast = good_cast()
    cast["roles"].append({**cast["roles"][0], "role": "kid", "age_band": "child", "kind": "minor"})
    assert "speaking_child" in hard_rules(run(cast=cast))


def test_a_third_woman_in_a_pool_of_two_is_unresolved_and_never_double_cast():
    cast = good_cast()
    for name in ("aunt", "cousin"):
        cast["roles"].append({**cast["roles"][2], "role": name, "first_scene": "act1-2", "kind": "minor"})
    findings = run(cast=cast)
    assert [f.card for f in findings if f.rule == "casting"] == ["cousin"]


def test_a_location_or_spot_outside_the_library_fails():
    assert "ambience" in hard_rules(run(cards=with_card(0, ambience={"spots": ["nope", "door_close", "keyboard"], "recurring_sound": "x"})))


def test_a_cliff_ending_in_the_middle_of_an_act_fails():
    cards = with_card(0, ending_type="cliff")
    assert "ending" in hard_rules(run(cards=cards))


def test_the_anchor_verifier_fails_contradicted_absent_and_unsupported_but_lets_colour_be_absent():
    from app.audiodrama.plan_review import PlanReviewer
    _, cards = parsed()
    data = {"anchors": [{"card": "act1-1", "anchor": "act1-1.a1", "verdict": "contradicted", "why": "other number"},
                        {"card": "act1-2", "anchor": "act1-2.a1", "verdict": "absent", "why": "not there"}],
            "claims": [{"card": "act2-1", "claim": "she confessed", "verdict": "unsupported", "why": "invented"}, {"card": "act2-1", "claim": "tea", "verdict": "colour", "why": ""}]}
    found = PlanReviewer._verdicts(data, cards)
    assert {(f.card, f.rule) for f in found} == {("act1-1", "anchor"), ("act1-2", "anchor"), ("act2-1", "new_claim")}
    cards[1].anchors[0].cls = "colour"
    assert {f.card for f in PlanReviewer._verdicts(data, cards)} == {"act1-1", "act2-1"}


def test_the_reviewer_and_verifier_calls_carry_cards_and_the_sentences_of_each_anchor():
    import asyncio

    from audiodrama_support import FakeGen

    from app.audiodrama.plan_review import PlanReviewer
    cast, cards = parsed()
    gen = FakeGen(plan={"findings": [{"card": "act1-1", "question": "prepared", "severity": "hard", "message": "no place"}], "anchors": [], "claims": []})
    reviewer = PlanReviewer(gen=gen)
    found = asyncio.run(reviewer.review(good_source(), cast, cards, "xx"))
    assert found[0].severity == HARD and found[0].card == "act1-1"
    asyncio.run(reviewer.verify_anchors(good_source(), cards, "xx"))
    verify = gen.calls[1][1]
    assert verify["cards"][0]["anchors"][0]["sentences"] == {"act1.s1": "The detective came."}


def test_a_role_known_by_its_own_call_may_introduce_itself_by_function_and_one_role_may_hold_several_court_functions():
    cast = good_cast()
    cast["roles"][0].update(function="usher, clerk", introduction={"method": "M5", "line": "all rise", "tokens": ["rise"], "by": "detective"})
    assert "introduction" not in hard_rules(run(cast=cast))
    findings = run(cast=cast)
    assert not any(f.rule == "introduction" for f in findings)


def test_a_callback_to_a_fact_nobody_played_only_warns_and_counts_as_the_play():
    cards = good_cards()
    cards[1]["anchors"][0]["callback"] = True
    findings = run(cards=cards)
    assert any(f.rule == "callback" and f.severity == WARN for f in findings) and "callback" not in hard_rules(findings)


def test_a_scene_of_the_past_layer_after_the_death_follows_the_grief_rules_not_the_before_death_rules():
    cards = good_cards()
    cards[2].update(phase="after_death", transition_in={"type": "to_past", "motif": "past"}, narrator_line="سه هفته قبل")
    for p in cards[2]["characters"]:
        p.update(entry_state="sad", peak="sad", exit_state="sad", grief_class="close_family")
    assert "past_grief" not in hard_rules(run(cards=cards))
