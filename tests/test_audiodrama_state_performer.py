"""The performance pass with the feeling chain: the model's states are checked as a chain, the state picks the first delivery, the past is quicker."""

import asyncio

import pytest
from audiodrama_plan_support import CFG, POOL, parsed
from audiodrama_support import FakeGen

from app.audiodrama.agents import DirectorError
from app.audiodrama.casting import CastingAllocator
from app.audiodrama.dialogue import ScreenplayBuilder
from app.audiodrama.parser import ScriptParser
from app.audiodrama.state_performer import StatefulPerformer

CAST, CARDS = parsed()
CASTING = CastingAllocator(CFG).allocate(CAST, CARDS, POOL)
BUILDER = ScreenplayBuilder(CFG, "fa", CAST, CASTING)
BODY = "mother  «sad»\n  one two three, detective.\n\nfather  «sad»\n  yes.\n\nmother  «sad»\n  why.\n"


def script(index=1, body=BODY):
    return ScriptParser(CFG).parse(BUILDER.build("x", [CARDS[index]], [body]), "fa")


def out(G=0.6, T=0.3, A=0.2, V=0.1, trigger=""):
    return {"trigger": trigger, "intent": "x", "out": {"G": G, "T": T, "A": A, "V": V}}


def answer(states, space="kitchen", texts=None):
    texts = texts or ["<neutral>این نمایش، اقتباسی از یک پروندهٔ واقعی است.", "<neutral>one two three, detective.", "<neutral>yes.", "<neutral>why."]
    lines = [{"id": f"L00{i + 1}", "text": t, "perspective": "narration" if i == 0 else "close"} for i, t in enumerate(texts)]
    for line, state in zip(lines[1:], states, strict=True):
        line["state"] = state
    return {"scenes": [{"id": "S1", "space": space, "lines": lines}]}


def performer(gen, index=1):
    return StatefulPerformer([CARDS[index]], CAST, gen=gen)


def test_the_cards_and_the_start_states_go_to_the_model_and_the_state_prompt_is_in_the_prefix():
    p = performer(FakeGen())
    payload = p.extra_payload(script())
    assert payload["cards"][0]["people"]["mother"]["start"]["G"] == CFG.states.grief_floor["close_family"]
    assert "THE FEELING OF A PERSON IS A CHAIN" in p.prefix("fa")


def test_a_good_chain_passes_and_the_state_chooses_the_first_delivery():
    p, s = performer(FakeGen()), script()
    data = answer([out(), out(T=0.2), out(T=0.3)])
    assert p.extra_problems(s, data) == []
    rows = {line["id"]: line for scene in data["scenes"] for line in scene["lines"]}
    p.finish(s, rows)
    assert rows["L002"]["text"].startswith("<mourning_trembling>one two") and rows["L003"]["text"].startswith("<mourning_quiet>") and rows["L001"]["text"].startswith("<neutral>")
    assert p.record_dump()[0]["in_"]["G"] == CFG.states.grief_floor["close_family"] and p.records[2].in_ == p.records[0].out


def test_grief_under_the_floor_a_missing_state_and_a_forbidden_marker_are_refused():
    p, s = performer(FakeGen()), script()
    assert any("floor" in m for m in p.extra_problems(s, answer([out(G=0.2), out(), out()])))
    data = answer([out(), out(), out()])
    del data["scenes"][0]["lines"][2]["state"]
    assert any("needs state.out" in m for m in p.extra_problems(s, data))
    data = answer([out(), out(), out()], texts=["<neutral>x.", "<joyful>one two three, detective.", "<neutral>yes.", "<neutral>why."])
    assert any("marker joyful" in m for m in p.extra_problems(s, data))


def test_a_scene_of_the_past_is_quicker_by_the_config_delta():
    p, s = performer(FakeGen(), 2), script(2, "mother  «x»\n  one.\n\nfather  «x»\n  two.\n")
    base = CFG.performance.deliveries["neutral"].speed
    data = answer([out(G=0, T=0, A=0.2, V=0.5), out(G=0, T=0, A=0.2, V=0.5)], texts=["<neutral>x.", "<neutral>one.", "<neutral>two."])
    data["scenes"][0]["lines"] = data["scenes"][0]["lines"][:3]
    rows = {line["id"]: line for line in data["scenes"][0]["lines"]}
    p.finish(s, rows)
    assert f"speed={base + CFG.time_layers.past.tempo_delta:g}" in rows["L002"]["text"]


def test_the_whole_pass_retries_with_the_chain_problems_then_writes_the_text():
    bad, good = answer([out(G=0.2), out(), out()]), answer([out(), out(T=0.2), out(T=0.3)])
    gen = FakeGen(plan=[bad, good])
    s = script()
    text = BUILDER.build("x", [CARDS[1]], [BODY])
    final, record = asyncio.run(performer(gen).perform(s, text, {}))
    assert any("floor" in m for m in gen.calls[1][1]["your_last_text_was_refused_fix_this"]) and "<mourning_trembling>" in final


def test_a_pass_that_stays_refused_is_an_error():
    gen = FakeGen(plan=answer([out(G=0.2), out(), out()]))
    with pytest.raises(DirectorError, match="floor"):
        asyncio.run(performer(gen).perform(script(), BUILDER.build("x", [CARDS[1]], [BODY]), {}))


def test_a_person_whose_traits_ask_for_fillers_and_has_none_is_sent_back_with_the_filler_problem():
    long = "کلمه " * 60
    body = f"officer  «x»\n  {long}.\n\ndetective  «x»\n  {long}.\n"
    s = ScriptParser(CFG).parse(BUILDER.build("x", [CARDS[0]], [body]), "fa")
    p = StatefulPerformer([CARDS[0]], CAST, gen=FakeGen())
    p.profiles = {"officer": {"hesitation_behavior": 0.9}}
    rows = {"L001": {"text": "<neutral>x"}, "L002": {"text": f"<neutral>{long}."}, "L003": {"text": f"<neutral>{long}."}}
    assert any("officer: 0.0 fillers per 100 words" in m for m in p._filler_problems(s, rows))
    rows["L002"]["text"] = "<neutral>ام... " + long + ". ام... یعنی... ام..."
    assert not any("officer" in m for m in p._filler_problems(s, rows))
