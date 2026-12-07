"""The dialogue writer: one card at a time, checked against the card, asked again with the exact problems, assembled into the screenplay the app reads."""

import asyncio
import json

import pytest
from audiodrama_plan_support import CFG, POOL, good_source, parsed
from audiodrama_support import FakeGen

from app.audiodrama.agents import DirectorError
from app.audiodrama.casting import CastingAllocator
from app.audiodrama.dialogue import DialogueWriter, ScreenplayBuilder
from app.audiodrama.parser import ScriptParser
from app.core.ai_config import ai_config

CAST, CARDS = parsed()
CASTING = CastingAllocator(CFG).allocate(CAST, CARDS, POOL)
GOOD = "officer  «x»\n  detective, welcome to the desk, one two three.\n\ndetective  «x»\n  officer, one and two.\n\nofficer  «x»\n  yes detective.\n"
BAD = "officer  «x»\n  hello, one two three.\n\ndetective  «x»\n  hi.\n"


def write(gen, card=0, heard=None, previous=None):
    return asyncio.run(DialogueWriter(gen=gen).write_card(CARDS[card], CAST, CASTING, good_source(), heard or [], previous, "fa"))


def test_the_writer_is_an_agent_and_sees_one_card_its_facts_and_what_was_heard():
    assert ai_config.agents["audiodrama_dialogue_writer"].role == "drama_writer"
    gen = FakeGen(screenplay=GOOD)
    write(gen, heard=[{"scene": "s0", "claim": "old"}], previous={"id": "s0", "last_lines": [], "exit_states": {}})
    payload = gen.calls[0][1]
    assert payload["card"]["id"] == "act1-1" and payload["card"]["anchors"][0]["must_be_true"] == "a fact"
    assert "The detective came." not in json.dumps(payload) and "keywords" not in payload["card"]["anchors"][0] and "facts" not in payload
    assert payload["heard_before"][0]["claim"] == "old" and [c["role"] for c in payload["cast"]] == ["detective", "officer"] and payload["cast"][0]["introduction"]["method"] == "M1"


def test_a_text_that_fails_the_checks_is_asked_again_with_the_problems():
    gen = FakeGen(screenplay=[BAD, GOOD])
    assert "welcome to the desk" in write(gen)
    refused = gen.calls[1][1]["your_last_text_was_refused_fix_this"]
    assert any("place words" in p for p in refused) and any("without being introduced" in p for p in refused)


def test_a_text_that_never_passes_is_an_error_with_the_card_the_text_and_the_findings():
    with pytest.raises(DirectorError) as error:
        write(FakeGen(screenplay=BAD))
    message = str(error.value)
    assert "act1-1" in message and "place words" in message and "hello, one two three" in message
    assert CFG.dialogue.max_rounds == 5


def test_a_text_the_program_cannot_read_is_refused_with_the_reason():
    gen = FakeGen(screenplay=["nonsense without any speaker", GOOD])
    write(gen)
    assert "could not be read" in gen.calls[1][1]["your_last_text_was_refused_fix_this"][0]


def test_all_cards_are_written_in_order_a_bridge_is_the_narrators_line_and_the_screenplay_is_readable():
    bridge = {"id": "act1-3", "act": "act1", "tier": "C", "function": "bridge", "characters": [], "location": "", "time_layer": "present", "phase": "after_death", "words_target": 0, "ending_type": "button",
              "transition_in": {"type": "none", "motif": ""}, "narrator_line": "Weeks passed.", "anchors": []}
    from audiodrama_plan_support import good_cards

    from app.audiodrama.cards import cards_from_list
    rows = good_cards()[:1] + [bridge]
    cards = cards_from_list(rows, CFG)
    gen = FakeGen(screenplay=GOOD)
    writer = DialogueWriter(gen=gen)
    bodies = asyncio.run(writer.write_all(cards, CAST, CASTING, good_source(), "fa"))
    assert bodies[1].strip().endswith("Weeks passed.") and len(gen.calls) == 1
    text = ScreenplayBuilder(CFG, "fa", CAST, CASTING).build("x", cards, bodies)
    script = ScriptParser(CFG).parse(text, "fa")
    assert [s.space for s in script.scenes] == ["office", "none"] and script.lines()[0].text == CFG.disclaimer["fa"].text
    assert set(script.characters) == {"راوی", "detective", "officer", "clerk"}


def test_the_writers_prefix_holds_the_voice_rules_and_no_act_level_drama_rules():
    prefix = DialogueWriter._prefix("fa")
    assert "REGISTER BY PLACE, AGE AND RELATION" in prefix and "THE FORMAT" not in prefix


def test_the_dialogue_reviewer_gets_each_scene_with_its_anchors_and_returns_findings():
    from audiodrama_support import FakeGen as Gen

    from app.audiodrama.dialogue import DialogueReviewer
    bridge_less = [CARDS[0]]
    script = ScriptParser(CFG).parse(ScreenplayBuilder(CFG, "fa", CAST, CASTING).build("x", bridge_less, [GOOD]), "fa")
    gen = Gen(plan={"findings": [{"scene": "act1-1", "line": "L002", "question": "translated", "severity": "warn", "message": "stiff", "corrected": "x"}]})
    found = asyncio.run(DialogueReviewer(gen=gen).review(script, bridge_less, "fa"))
    payload = gen.calls[0][1]
    assert found[0]["question"] == "translated" and payload["scenes"][0]["anchors"][0]["claim"] == "a fact" and payload["scenes"][0]["lines"][1]["role"] == "officer"


def test_a_native_correction_that_breaks_a_dialogue_check_is_taken_back():
    from app.audiodrama.dialogue import revert_breaking_corrections
    from app.audiodrama.dialogue_qa import DialogueChecker
    from app.audiodrama.edit import replace_line
    builder = ScreenplayBuilder(CFG, "fa", CAST, CASTING)
    text = builder.build("x", [CARDS[0]], [GOOD])
    script = ScriptParser(CFG).parse(text, "fa")
    original = {i.id: i.text for i in script.lines()}
    broken = next(i for i in script.lines() if "desk" in i.text)
    text = replace_line(text, script, broken.id, "welcome, one two three.")
    broken.text = "welcome, one two three."
    fixed, reverted = revert_breaking_corrections(text, script, original, [broken.id], [CARDS[0]], CAST, DialogueChecker(CFG, "fa"))
    assert reverted == [broken.id] and "welcome to the desk" in fixed and broken.text == original[broken.id]
