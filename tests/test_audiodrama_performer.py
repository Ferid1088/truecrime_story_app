"""The performance pass: what the program refuses before anything is voiced, and what it writes into the screenplay (markers, perspectives, spaces, the reviewer's correction of a segment)."""

import asyncio

import pytest
from audiodrama_support import FakeGen

from app.audiodrama.agents import DirectorError
from app.audiodrama.parser import ScriptError, ScriptParser
from app.audiodrama.performance import count_fillers, filler_target
from app.audiodrama.performer import PerformanceDirector
from app.core.ai_config import ai_config

CFG = ai_config.audiodrama_settings()
FA = CFG.pool("fa")
TEXT = f"""نمایش
Cast
راوی  Bill {CFG.narrator_voice_id} narrator
زن  {FA[0].name} {FA[0].id} a woman
=====
Scene 1 — x
=====
راوی  «آرام»
  دوم آوریل، حدود نه صبح.

زن  «مردد»
  فکر می‌کنم مال آدمه. ساعت نُه بود.

زن  «ترسیده»
  نه، خم شدم ببینم—
"""


def script():
    return ScriptParser().parse(TEXT, "fa")


GOOD = {"scenes": [{"id": "S1", "space": "outdoors", "lines": [
    {"id": "L001", "text": "<neutral>دوم آوریل، حدود نه صبح.", "perspective": "narration"},
    {"id": "L002", "text": "<unsure>ام... فکر می‌کنم... <sure>مال آدمه. <swallow> ساعت نُه بود.", "perspective": "close"},
    {"id": "L003", "text": "<afraid speed=1.15>نه، خم شدم ببینم—", "perspective": "far"}]}]}


class PerformGen(FakeGen):
    """Answers the performance call with the plan and the reviewer's call with a corrected segment."""

    def __init__(self, plan, corrected=None):
        super().__init__(plan=plan)
        self.corrected = corrected or {}

    async def generate_structured(self, role, system, user, **extra):
        import json

        from app.providers.generation.base import GenerationResult
        data = json.loads(user)
        if "beats" in data:
            rows = [{"beat_id": b["beat_id"], "ok": b["beat_id"] not in self.corrected, "problems": [], "corrected": self.corrected.get(b["beat_id"])} for b in data["beats"]]
            return {"beats": rows}, GenerationResult(text="", model="fake", provider="fake")
        return await super().generate_structured(role, system, user, **extra)


def director(gen):
    return PerformanceDirector(gen=gen)


def test_a_good_answer_passes_and_the_checks_name_what_is_wrong_with_a_bad_one():
    d, s = director(FakeGen()), script()
    assert d.problems(s, GOOD) == []
    bad = {"scenes": [{"id": "S1", "space": "moon", "lines": [
        {"id": "L001", "text": "<neutral>ام... دوم آوریل.", "perspective": "narration"},
        {"id": "L002", "text": "<unsure>ام... فکر می‌کنم مال آدمه. ساعت ده بود، و یه ماشین سیاه با دو مرد اومد.", "perspective": "underwater"},
        {"id": "L003", "text": "<mumbling>نه، خم شدم ببینم.", "perspective": "far"}]}]}
    found = " | ".join(d.problems(s, bad))
    for expected in ("space 'moon'", "narrator's words must stay", "perspective 'underwater'", "no filler", "neither a delivery"):
        assert expected in found
    assert "L003" in found and "{}" not in found
    assert any("missing" in p for p in d.problems(s, {"scenes": [{"id": "S1", "space": "outdoors", "lines": GOOD["scenes"][0]["lines"][:2]}]}))


def test_a_line_cut_off_by_a_dash_keeps_its_dash_and_a_line_keeps_a_sentence_mark():
    d, s = director(FakeGen()), script()
    lines = [dict(r) for r in GOOD["scenes"][0]["lines"]]
    lines[2]["text"] = "<afraid>نه، خم شدم ببینم..."
    problems = d.problems(s, {"scenes": [{"id": "S1", "space": "outdoors", "lines": lines}]})
    assert any("dash" in p for p in problems)


def test_the_pass_writes_the_markers_perspectives_and_the_space_into_the_screenplay_and_it_reads_back():
    s = script()
    text, record = asyncio.run(director(PerformGen(GOOD)).perform(s, TEXT, {}))
    parsed = ScriptParser().parse(text, "fa")
    lines = parsed.lines()
    assert parsed.scenes[0].space == "outdoors"
    assert [line.perspective for line in lines] == ["narration", "close", "far"]
    assert [seg.delivery for seg in lines[1].segments] == ["unsure", "sure", "swallow", "sure"]
    assert lines[1].text == "ام... فکر می‌کنم... مال آدمه. ساعت نُه بود." and lines[2].unfinished and lines[2].segments[0].speed == 1.15
    assert lines[0].text == "دوم آوریل، حدود نه صبح." and record["segment_review"]["changed"] == []


def test_the_reviewers_correction_of_a_segment_goes_back_into_its_line_but_not_when_it_drops_a_filler():
    gen = PerformGen(GOOD, corrected={"L002.0": "فکر می‌کنم..."})
    text, record = asyncio.run(director(gen).perform(script(), TEXT, {}))
    assert "L002.0" in record["segment_review"]["kept_original"] and "ام..." in ScriptParser().parse(text, "fa").lines()[1].text
    gen = PerformGen(GOOD, corrected={"L002.1": "مال یه آدمه."})
    text, record = asyncio.run(director(gen).perform(script(), TEXT, {}))
    taken = ScriptParser().parse(text, "fa").lines()[1].text
    assert ("L002.1" in record["segment_review"]["changed"]) == ("مال یه آدمه." in taken)


def test_a_changed_number_is_found_in_a_characters_line():
    d, s = director(FakeGen()), script()
    line = s.lines()[1]
    line.text = "ساعت 9 بود."
    assert "a number changed" in d._character_problems(line, "ساعت 10 بود.", set())


def test_a_refused_answer_is_asked_for_again_with_the_problems_and_after_the_retries_the_pass_stops():
    bad = {"scenes": [{"id": "S1", "space": "moon", "lines": []}]}
    gen = PerformGen([bad, GOOD])
    asyncio.run(director(gen).perform(script(), TEXT, {}))
    assert "your_last_text_was_refused_fix_this" in gen.calls[1][1] and "your_last_text_was_refused_fix_this" not in gen.calls[0][1]
    with pytest.raises(DirectorError, match="refused after retries"):
        asyncio.run(director(PerformGen(bad)).perform(script(), TEXT, {}))


def test_the_fillers_are_counted_by_the_languages_table_and_a_hesitant_character_is_expected_to_use_more():
    assert count_fillers("ام... فکر می‌کنم... اِ... خب… یعنی نه", CFG, "fa") == 3          # «یعنی نه» without dots is a plain word
    assert count_fillers("ام... فکر می‌کنم", CFG, "de") == 0
    assert filler_target({"hesitation_behavior": 0.9}, CFG) > filler_target({"hesitation_behavior": 0.1}, CFG) + 5


def test_the_checks_find_a_monotone_reading_unsure_people_without_fillers_and_one_perspective_everywhere():
    from app.audiodrama.performance_qa import performance_findings

    row = "زن  «مردد»\n  <neutral>{}\n"
    body = "".join(row.format("سلام، من اینجام. یک دو سه چهار پنج شش هفت هشت.") for _ in range(8))
    text = TEXT.split("=====")[0] + "=====\nScene 1 — x\n=====\n" + body
    found = {f.kind for f in performance_findings(ScriptParser().parse(text, "fa"), CFG)}
    assert {"monotone_speed", "unsure_without_filler", "same_perspective", "no_nonverbal_sounds", "delivery_never_changes", "filler_rate"} <= found
    varied = TEXT.replace("نه، خم شدم ببینم—", "<afraid speed=1.2>نه، <unsure speed=0.8>ام... خم شدم ببینم—").replace("فکر می‌کنم مال", "<sigh><sure>ام... فکر می‌کنم مال")
    quiet = {f.kind for f in performance_findings(ScriptParser().parse(varied, "fa"), CFG)}
    assert "no_nonverbal_sounds" not in quiet and "unsure_without_filler" not in quiet
    assert performance_findings(ScriptParser().parse(TEXT, "fa"), CFG) == []        # a drama without performance markers is not judged by them


def test_an_unsure_segment_without_a_filler_and_a_scene_of_one_perspective_are_refused_before_voicing():
    d, s = director(FakeGen()), script()
    lines = [dict(r) for r in GOOD["scenes"][0]["lines"]]
    lines[1]["text"] = "<unsure>فکر می‌کنم مال آدمه. ساعت نُه بود."
    assert any("must hesitate" in p for p in d.problems(s, {"scenes": [{"id": "S1", "space": "outdoors", "lines": lines}]}))
    many = "".join("زن  «مردد»\n  سلام.\n" for _ in range(7))
    flat = ScriptParser().parse(TEXT.split("Scene 1")[0] + "Scene 1 — x\n=====\n" + many, "fa")
    rows = {line.id: {"id": line.id, "text": "<neutral>سلام.", "perspective": "close"} for line in flat.lines()}
    assert any("different distances" in p for p in d._flat_scenes(flat, rows))


def test_the_loudness_a_delivery_asks_for_goes_back_on_the_take_after_the_normalisation():
    from app.audiodrama.performance import level_offset_db

    tired, shout = (ScriptParser().parse(TEXT.replace("فکر می‌کنم مال آدمه. ساعت نُه بود.", body), "fa").lines()[1] for body in ("<tired>آهسته بگو.", "<shout>بلند بگو."))
    assert level_offset_db(tired, CFG) == CFG.performance.deliveries["tired"].level_db and level_offset_db(shout, CFG) > level_offset_db(tired, CFG) + 1.5


def test_no_one_whispers_in_a_film_there_is_no_whisper_delivery_and_the_marker_is_refused():
    assert "whisper" not in CFG.performance.deliveries
    with pytest.raises(ScriptError, match="neither a delivery nor a nonverbal sound"):
        ScriptParser().parse(TEXT.replace("فکر می‌کنم مال آدمه. ساعت نُه بود.", "<whisper>آهسته بگو."), "fa")


def test_a_grieving_person_and_a_blunt_speaker_are_not_asked_for_fillers_but_a_hesitant_one_is():
    from app.audiodrama.performance_qa import performance_findings

    def kinds(tone, traits):
        head = TEXT.split("=====")[0]
        body = "".join(f"زن  «x»\n  <{tone}>سلام، من اینجام. یک دو سه چهار پنج شش هفت هشت.\n" for _ in range(8))
        script = ScriptParser().parse(head + "=====\nScene 1 — x\n=====\n" + body, "fa")
        script.characters["زن"].profile = traits
        return {f.kind for f in performance_findings(script, CFG) if f.kind == "filler_rate"}

    assert kinds("neutral", {"hesitation_behavior": 0.9}) == {"filler_rate"}
    assert kinds("neutral", {"hesitation_behavior": 0.1}) == set()
    assert kinds("mourning_quiet", {"hesitation_behavior": 0.9}) == set()
