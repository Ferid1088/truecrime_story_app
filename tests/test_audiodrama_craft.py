"""Text quality v3: the craft rules of the spoken text, the plan's craft rules and the feeling arc. The cases here are invented (a lighthouse keeper, a ferryman, a constable), never a real case."""

import asyncio
import copy

import pytest
from audiodrama_plan_support import (
    CFG,
    POOL,
    card,
    good_cards,
    good_cast,
    good_source,
    install_pool,
    parsed,
    person,
    role,
)
from audiodrama_support import FakeGen

from app.audiodrama.cards import cards_from_list, cast_plan_from_dict
from app.audiodrama.casting import CastingAllocator
from app.audiodrama.dialogue import DialogueWriter
from app.audiodrama.dialogue_craft import CraftChecker
from app.audiodrama.director import Director
from app.audiodrama.models import DramaPlan, Interaction, Line
from app.audiodrama.parser import ScriptParser
from app.audiodrama.plan_review import PlanChecker
from app.audiodrama.planner import InteractionPlanner
from app.audiodrama.states import State, StateChain, StateRecord
from app.audiodrama.vocab import InteractionType


@pytest.fixture(autouse=True)
def pool(monkeypatch):
    install_pool(monkeypatch)


EN = CraftChecker(CFG, "en")
FA = CraftChecker(CFG, "fa")


def cast_of(*extra):
    rows = [role("keeper", "keeper", "male", "old", "major", "s1", "constable", ["keeper"], grief="none"),
            role("constable", "constable", "male", "middle_aged", "major", "s1", "keeper", ["constable"], address_forms={"keeper": "Mister Ardo"}),
            role("ferryman", "ferryman", "male", "young", "minor", "s1", "constable", ["ferryman"]), *extra]
    return cast_plan_from_dict({"roles": rows, "warnings": [], "withheld_forms": {}}, CFG)


def scene_card(**extra):
    people = [person("keeper", "uneasy", "worried", "worried", True), person("constable", "neutral", "neutral", "neutral", True), person("ferryman", "neutral", "neutral", "neutral", True)]
    row = card("s1-1", "s1", "police_office", "present", "before_death", people, "s1.s1", "keeper", action="the keeper lifts the cracked lamp glass onto the desk", **extra)
    return cards_from_list([row], CFG)[0]


def lines(*items):
    """(speaker, text[, unfinished]) -> Lines."""
    return [Line(id=f"L{n:03d}", speaker=i[0], text=i[1], unfinished=len(i) > 2 and i[2]) for n, i in enumerate(items, 1)]


# -- what a character never says -----------------------------------------------------------------------
def test_a_character_who_cites_a_document_or_the_press_is_refused_but_not_in_court():
    said = lines(("constable", "It says here the lamp was dark for a week."), ("keeper", "The newspaper got it wrong."))
    assert len(EN.sources(said)) == 2
    assert EN.sources(lines(("constable", "The lamp was dark, I saw it myself."))) == []
    assert "court" not in {c.function for c in [scene_card()]}
    court = scene_card(function="court")
    assert not any("cites a document" in p for p in EN.scene(court, cast_of(), said))


def test_a_recited_date_and_numbers_read_out_are_refused_and_a_natural_time_is_not():
    assert EN.dates(lines(("keeper", "It was the third of March, around nine.")))
    assert EN.dates(lines(("keeper", "She is thirty eight, two children, twelve and fifteen, born in seventy.")))
    assert EN.dates(lines(("keeper", "It was this morning, around nine."))) == []
    assert FA.dates(lines(("keeper", "امروز، دوم آوریل بود."))) and FA.dates(lines(("keeper", "امروز صبح بود."))) == []


def test_a_statement_phrase_and_a_line_that_copies_the_source_are_refused():
    assert EN.sources(lines(("keeper", "My wife and I both say the same.")))
    sentences = ["The lamp had been dark for a full week before the boat was found."]
    assert EN.transplant(lines(("keeper", "Dark for a full week before the boat, yes.")), sentences)
    assert EN.transplant(lines(("keeper", "I never lit it, not that week.")), sentences) == []


def test_the_writer_gets_no_source_sentence_and_no_keyword_to_deliver():
    from audiodrama_plan_support import good_source

    cast, cards = parsed()
    payload = DialogueWriter(gen=FakeGen()).payload(cards[0], cast, good_source(), [], None, "en")
    text = str(payload)
    assert "The detective came." not in text and "keywords" not in text and payload["card"]["anchors"][0]["must_be_true"]


def test_a_self_introduction_like_a_form_is_refused_unless_the_method_is_m2():
    spoken = lines(("keeper", "I am the keeper of this light, you see."), ("constable", "Sit down."))
    assert EN.introductions(scene_card(), cast_of(), spoken)
    m2 = cast_plan_from_dict({"roles": [role("keeper", "keeper", "male", "old", "major", "s1", "keeper", ["keeper"], method="M2"), role("constable", "constable", "male", "middle_aged", "major", "s1", "keeper", ["constable"]),
                                        role("ferryman", "ferryman", "male", "young", "minor", "s1", "constable", ["ferryman"])], "warnings": [], "withheld_forms": {}}, CFG)
    assert EN.introductions(scene_card(), m2, spoken) == []


def test_a_long_monologue_turn_is_refused_except_for_the_talkative_person():
    long = lines(("keeper", " ".join(["word"] * (CFG.dialogue.craft.max_turn_words + 1)) + "."), ("constable", "Yes."))
    assert EN.turns(scene_card(), long)
    talker = scene_card(trait_demo={"role": "keeper", "trait": "talkative", "description": "talks", "share_target": 0.6})
    assert EN.turns(talker, long) == []


def test_a_line_that_starts_with_an_ellipsis_and_one_person_speaking_twice_in_a_row_are_refused():
    found = EN.shape(lines(("keeper", "Come here, boy."), ("keeper", "... lie down."), ("constable", "Well?")))
    assert any("starts with an ellipsis" in p for p in found) and any("speaks twice in a row" in p for p in found)
    assert EN.shape(lines(("keeper", "Come here."), ("constable", "Well?"), ("keeper", "Nothing."))) == []


# -- show, do not ask --------------------------------------------------------------------------------
def test_a_scene_of_question_and_answer_is_refused_and_a_scene_of_action_is_not():
    qa = lines(*[(("constable", "Where was it?") if n % 2 == 0 else ("keeper", "By the rocks.")) for n in range(10)])
    found = EN.questions(qa)
    assert any("questions" in p for p in found) and any("in a row" in p for p in found)
    acted = lines(("constable", "Look at that glass."), ("keeper", "Mind your hand!"), ("ferryman", "Is it cracked?"), ("keeper", "Not by the storm."), ("constable", "Put it down."), ("keeper", "It was dark—"),
                  ("ferryman", "Dark? How dark?"), ("constable", "Let him finish."), ("keeper", "Black. The whole shore."), ("ferryman", "I saw a boat."))
    assert EN.questions(acted) == []


# -- redundancy ----------------------------------------------------------------------------------------
def test_a_polite_word_of_address_in_every_other_line_is_refused():
    said = lines(*[("constable" if n % 2 == 0 else "keeper", "Sir, come along." if n % 2 == 0 else "Fine.") for n in range(12)])
    assert any("addresses the other person" in p for p in EN.address(scene_card(), cast_of(), said))
    said[2].text = said[4].text = said[6].text = said[8].text = said[10].text = "Come along."
    assert EN.address(scene_card(), cast_of(), said) == []


def test_an_address_form_in_nearly_every_line_is_refused():
    said = lines(*[("constable", "Mister Ardo, sit please."), ("keeper", "Fine."), ("constable", "Mister Ardo, take your time."), ("keeper", "Yes."), ("constable", "Mister Ardo, now the glass."), ("keeper", "No."),
                   ("constable", "Mister Ardo, more tea?"), ("keeper", "Maybe."), ("constable", "Mister Ardo, the boat then.")])
    assert any("addresses the other person" in p for p in EN.address(scene_card(), cast_of(), said))
    for n in (0, 2, 4, 6):
        said[n].text = said[n].text.replace("Mister Ardo, ", "")
    assert EN.address(scene_card(), cast_of(), said) == []


def test_the_same_offer_three_times_and_a_line_twice_are_refused():
    said = lines(("constable", "Shall we pause, no hurry at all."), ("keeper", "No, not tonight."), ("constable", "We can pause, no hurry at all."), ("keeper", "No, not tonight."), ("constable", "Pause when you like, no hurry at all."))
    found = EN.repeats([("s1-1", said)])
    assert any("no hurry at all" in p for p in found) and any("the same line" in p for p in found)
    assert EN.repeats([("s1-1", said[:2])]) == []
    assert EN.repeats([("s1-1", [said[1], said[2]])]) == []


def test_a_phrase_repeated_across_scenes_is_found_by_the_drama_check():
    one = lines(("keeper", "the lamp was never lit that night"))
    two = [Line(id="M001", speaker="keeper", text="never lit that night, I said"), Line(id="M002", speaker="keeper", text="never lit that night, again")]
    assert EN.drama([(scene_card(), one), (scene_card(), two)])


# -- the texture of speech -----------------------------------------------------------------------------
def test_a_scene_without_cutoffs_is_refused_and_one_with_a_dash_passes():
    plain = lines(*[("constable" if n % 2 else "keeper", f"turn number {n} said politely.") for n in range(12)])
    assert any("cut-offs" in p for p in EN.rates(plain))
    plain[3].unfinished = True
    assert not any("cut-offs" in p for p in EN.rates(plain))


# -- the plan ------------------------------------------------------------------------------------------
def test_a_played_card_without_an_action_is_refused():
    cast, cards = parsed()
    cards[0].action = ""
    found = PlanChecker(CFG, "xx").check(cast, cards, good_source())
    assert any(f.rule == "action" and f.card == "act1-1" and f.severity == "hard" for f in found)


def test_the_merge_rule_holds_across_an_act_border():
    rows = good_cards()
    twin = copy.deepcopy(rows[0])
    twin.update(id="act2-1", act="act2", title="the same room, next act")
    twin["anchors"][0].update(id="act2-1.a1", refs=["act2.s1"])
    twin["characters"] = [{**p, "first_appearance": False} for p in twin["characters"]]
    cast, cards = parsed(cards=[rows[0], twin])
    found = PlanChecker(CFG, "xx").check(cast, cards, good_source())
    assert any(f.rule == "merge" and f.card == "act2-1" for f in found)


def test_the_director_merges_two_cards_of_one_scene_across_an_act_border_when_the_fix_rounds_did_not():
    rows = good_cards()
    twin = copy.deepcopy(rows[1])
    twin.update(id="act2-0", act="act2", title="the same kitchen, next act")
    twin["anchors"][0].update(id="act2-0.a1", refs=["act2.s2"])
    twin["characters"] = [{**p, "first_appearance": False} for p in twin["characters"]]
    from test_audiodrama_director import ScriptedGen
    gen = ScriptedGen(good_cast(), {"act1": [[rows[0], rows[1]]], "act2": [[twin, rows[2]]]})
    result = asyncio.run(Director(gen=gen).plan(good_source(), "xx"))
    kitchen = result.cards[1]
    assert [c.id for c in result.cards] == ["act1-1", "act1-2", "act2-1"] and kitchen.merged[0] == "the same kitchen, next act"
    assert [a.id for a in kitchen.anchors] == ["act1-2.a1", "act2-0.a1"] and kitchen.action.count("torn coat") == 2


def test_a_cast_role_that_no_card_lets_speak_and_a_thin_cast_are_refused():
    cast_d = good_cast()
    cast_d["roles"].append(role("stranger", "stranger", "male", "young", "minor", "act1-1", "detective", ["stranger"]))
    cast, cards = parsed(cast=cast_d)
    found = PlanChecker(CFG, "xx").check(cast, cards, good_source())
    assert any(f.rule == "silent_role" and f.card == "stranger" for f in found)
    thin = good_cast()
    thin["roles"] = [r for r in thin["roles"] if r["role"] != "neighbour"]
    cards_d = good_cards()
    cards_d[2]["characters"] = [p for p in cards_d[2]["characters"] if p["role"] != "neighbour"]
    cast, cards = parsed(cast=thin, cards=cards_d)
    assert any(f.rule == "cast_thin" for f in PlanChecker(CFG, "xx").check(cast, cards, good_source()))


def test_more_than_one_self_introduction_in_the_cast_is_refused():
    cast_d = good_cast()
    for r in cast_d["roles"][:2]:
        r["introduction"] = {**r["introduction"], "method": "M2", "by": r["role"]}
    cast, cards = parsed(cast=cast_d)
    assert any(f.rule == "self_introductions" for f in PlanChecker(CFG, "xx").check(cast, cards, good_source()))


def test_a_drama_that_is_mostly_questioning_is_refused():
    cards_d = good_cards()
    for c in cards_d:
        c["function"] = "questioning"
    cast, cards = parsed(cards=cards_d)
    assert any(f.rule == "questioning_share" for f in PlanChecker(CFG, "xx").check(cast, cards, good_source()))


def test_the_dialogue_check_refuses_a_person_of_the_card_who_never_speaks():
    from test_audiodrama_dialogue_qa import BUILDER, CARDS, CAST, CHECKER
    body = "officer  «x»\n  detective, welcome to the desk, one two three.\n\nofficer  «x»\n  yes, one and two.\n"
    script = ScriptParser(CFG).parse(BUILDER.build("x", [CARDS[0]], [body]), "fa")
    assert any("never speak" in p for p in CHECKER.scene(script.scenes[0], script, CARDS[0], CAST).hard)


# -- the feeling arc -----------------------------------------------------------------------------------
CHAIN = StateChain(CFG)


def rec(n, out, markers=(), cls="close_family"):
    return StateRecord(line=f"L{n}", role="widow", phase="after_death", layer="present", out=out, markers=list(markers), inner=list(markers), seconds=5.0, grief_class=cls)


SEED = State(0.6, 0.2, 0.2, 0.1)


def chain(records, seed=SEED):
    CHAIN.link(records, {"widow": seed})
    return CHAIN.problems(records)[0]


def test_tears_in_the_first_lines_of_a_scene_are_refused_unless_the_person_enters_crying():
    early = [rec(1, State(0.6, 0.45, 0.3, 0.1))]
    assert any("tears 0.45 in line 1" in p for p in chain(early))
    assert not any("tears 0.45" in p for p in chain([rec(1, State(0.7, 0.65, 0.3, 0.0))], State(0.7, 0.62, 0.3, 0.0)))


def test_one_grief_delivery_for_many_lines_and_a_repeated_tag_combination_are_refused():
    same = [rec(n, State(0.6, 0.3, 0.2, 0.1), markers=["swallow", "strained"]) for n in range(1, 6)]
    found = chain(same)
    assert any("in more than 3 lines in a row" in p for p in found) and any("same inner markers" in p for p in found)


def test_a_grieving_person_with_six_lines_needs_three_deliveries_and_a_varied_arc_passes():
    flat = [rec(n, State(0.6, 0.3 if n % 3 else 0.2, 0.2, 0.1)) for n in range(1, 7)]
    assert any("different deliveries" in p for p in chain(flat))
    arc = [rec(1, State(0.6, 0.1, 0.1, 0.1)), rec(2, State(0.6, 0.1, 0.3, -0.1)), rec(3, State(0.6, 0.1, 0.5, -0.1)), rec(4, State(0.6, 0.1, 0.65, 0.1)), rec(5, State(0.6, 0.2, 0.45, 0.3)), rec(6, State(0.6, 0.35, 0.3, 0.1))]
    assert chain(arc, State(0.6, 0.1, 0.1, 0.1)) == []
    assert {CHAIN.class_of(r.out) for r in arc} >= {"grief_numb", "angry_grief", "grief_fond"}


# -- fillers and interruptions in the performance ---------------------------------------------------------
def test_the_interaction_plan_needs_the_interruptions_the_cutoff_lines_carry():
    from test_audiodrama_dialogue_qa import BUILDER, CARDS
    body = "\n".join(f"{'officer' if n % 2 else 'detective'}  «x»\n  line {n} goes on{' —' if n in (3, 7, 11) else '.'}\n" for n in range(1, 14))
    script = ScriptParser(CFG).parse(BUILDER.build("x", [CARDS[0]], [body]), "fa")
    plan = DramaPlan()
    assert any("planned interruptions" in p for p in InteractionPlanner(CFG).validate(script, plan))
    ids = [line.id for line in script.lines()]
    cut = [ids[ids.index(line.id) + 1] for line in script.lines() if line.unfinished][:3]
    kinds = [InteractionType.HARD_INTERRUPTION, InteractionType.SOFT_INTERRUPTION, InteractionType.COMPETITIVE_OVERLAP]
    plan.interactions = {i: Interaction(i, k, "presses") for i, k in zip(cut, kinds, strict=False)}
    assert not any("planned interruptions" in p for p in InteractionPlanner(CFG).validate(script, plan))


# -- the reviewer's hard findings are repaired before any voice ---------------------------------------------
def test_a_hard_reviewer_finding_sends_the_card_back_to_the_writer_with_the_finding():
    from test_audiodrama_dialogue import GOOD
    cast, cards = parsed()
    casting = CastingAllocator(CFG).allocate(cast, cards, POOL)
    fixed = GOOD.replace("one and two", "one and two again")
    hard = {"findings": [{"scene": "act1-1", "line": "L003", "question": "report", "severity": "hard", "message": "the officer reads out a report", "corrected": ""}]}
    gen = FakeGen(screenplay=[fixed], plan=[hard, {"findings": []}])
    bodies, findings = asyncio.run(DialogueWriter(gen=gen).repair_reviewed(cards[:1], [GOOD], cast, casting, good_source(), "fa"))
    assert bodies == [fixed.strip()] and findings == []
    asked = next(p for role_, p in gen.calls if p.get("your_last_text_was_refused_fix_this"))
    assert "reads out a report" in asked["your_last_text_was_refused_fix_this"][0] and asked["your_last_text"] == GOOD


def test_a_bridge_that_repeats_a_played_scene_after_the_fix_rounds_is_dropped_by_the_program():
    rows = good_cards()
    bridge = {"id": "act1-3", "act": "act1", "tier": "C", "function": "bridge", "title": "bridge", "location": "", "time_layer": "present", "phase": "before_death", "characters": [], "narrator_line": "The detective came.",
              "anchors": [{"id": "act1-3.a1", "claim": "a fact", "cls": "sourced", "refs": ["act1.s1"], "keywords": ["one"], "spoken_by": "detective", "callback": False}], "words_target": 0, "ending_type": "button",
              "transition_in": {"type": "none", "motif": ""}}
    from test_audiodrama_director import ScriptedGen
    gen = ScriptedGen(good_cast(), {"act1": [[rows[0], rows[1], bridge]], "act2": [rows[2:]]})
    result = asyncio.run(Director(gen=gen).plan(good_source(), "xx"))
    assert [c.id for c in result.cards] == ["act1-1", "act1-2", "act2-1"]


# -- text quality v4: a scene needs an event, no handling-only scenes, no announced roles, plain bridges ----------
def family_card():
    people = [person("keeper", "worried", "sad", "sad", True, grief="close_family"), person("constable", "worried", "sad", "sad", True, grief="close_family")]
    return cards_from_list([card("s1-1", "s1", "police_office", "present", "after_death", people, "s1.s1", "keeper", action="the two pack her coat into a box")], CFG)[0]


def test_people_who_know_each_other_never_announce_each_others_role_but_a_stranger_may_be_named():
    said = lines(("keeper", "You are her constable, I know."), ("constable", "Just pass the box."))
    assert any("announces who" in p for p in EN.announcing(family_card(), cast_of(), said))
    assert EN.announcing(family_card(), cast_of(), lines(("keeper", "Give me the box."), ("constable", "You never keep anything, do you?"))) == []
    assert EN.announcing(scene_card(), cast_of(), said) == []         # a card whose people are not close family or friends is not judged by this rule


def test_a_bridge_with_a_digit_a_month_or_two_numbers_is_refused_and_a_plain_sentence_passes():
    assert EN.bridge_plain("It was March 8 and nobody knew.", False) and EN.bridge_plain("Twenty five days passed, then nothing.", False)
    assert EN.bridge_plain("Weeks later, a dog found the bone.", False) == []
    assert FA.bridge_plain("پلیس تحقیق را شروع کرد.", False) and FA.bridge_plain("پلیس تحقیق رو شروع کرد.", False) == []
    assert EN.bridge_plain("It was March 8.", True) == []             # a deliberate dated jump


def test_a_played_card_without_a_turn_and_an_act_of_only_bridges_are_refused():
    cast, cards = parsed()
    cards[0].turning_point = ""
    found = PlanChecker(CFG, "xx").check(cast, cards, good_source())
    assert any(f.rule == "no_turn" and f.card == "act1-1" and f.severity == "hard" for f in found)
    cast, cards = parsed()
    for c in cards:
        if c.act == "act1":
            c.function, c.tier = "bridge", "C"
            c.narrator_line = "Time passed."
    assert any(f.rule == "act_without_scene" for f in PlanChecker(CFG, "xx").check(cast, cards, good_source()))


def test_the_reviewers_scene_answers_become_hard_findings_for_no_gain_and_too_much_handling():
    from types import SimpleNamespace as NS
    cast, cards = parsed()
    script = NS(scenes=[NS(items=[Line(id=f"L{n}", speaker="officer", text="x") for n in range(10)])])
    from app.audiodrama.dialogue import DialogueReviewer
    review = DialogueReviewer(gen=FakeGen())
    none = review.scene_findings([{"scene": "act1-1", "gain": "none", "business_lines": []}], script, cards[:1])
    handling = review.scene_findings([{"scene": "act1-1", "gain": "clear", "business_lines": ["L1", "L2", "L3"]}], script, cards[:1])
    small = review.scene_findings([{"scene": "act1-1", "gain": "small", "learns": "a", "business_lines": []}], script, cards[:1])
    assert [f["question"] for f in small] == ["gain"] and "a" in small[0]["message"]
    fine = review.scene_findings([{"scene": "act1-1", "gain": "clear", "business_lines": ["L1"]}], script, cards[:1])
    assert [f["question"] for f in none] == ["gain"] and [f["question"] for f in handling] == ["business"] and fine == []
    assert all(f["severity"] == "hard" for f in none + handling)


def test_a_withheld_name_in_a_cast_row_is_a_finding_of_that_role_so_the_cast_plan_is_repaired():
    cast, cards = parsed()
    cast.roles[0].reinforcements = ["Zed Quill again"]
    found = PlanChecker(CFG, "xx").check(cast, cards, good_source())
    assert any(f.rule == "withhold" and f.card == cast.roles[0].role for f in found)


def test_a_sentence_that_a_later_card_still_repeats_after_the_fix_rounds_is_cut_from_its_anchor_by_the_program():
    rows = good_cards()
    rows[2]["anchors"][0]["refs"] = ["act1.s1"]          # the first card of act 1 already plays it
    from test_audiodrama_director import ScriptedGen
    gen = ScriptedGen(good_cast(), {"act1": [rows[:2]], "act2": [rows[2:]]})
    result = asyncio.run(Director(gen=gen).plan(good_source(), "xx"))
    assert [c.id for c in result.cards] == ["act1-1", "act1-2", "act2-1"] and result.cards[2].anchors == []
