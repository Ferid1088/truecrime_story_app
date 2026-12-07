"""The timeline puts every voice at the time of the real words: an interruption comes in before the last word of the line it cuts off, beds run under scenes, a sound holds the story only briefly."""

import asyncio
from pathlib import Path

import pytest
from audiodrama_support import FIXTURE, SAMPLE_PLAN, FakeSounds, FakeVoices

from app.audiodrama.models import DramaPlan, Interaction, SoundSpec
from app.audiodrama.parser import ScriptParser
from app.audiodrama.production import DramaProduction
from app.audiodrama.store import plan_from_dict
from app.audiodrama.studio import SoundStudio, TakeStudio
from app.audiodrama.timeline import SoundFile, TimelineBuilder
from app.audiodrama.vocab import InteractionType
from app.core.ai_config import ai_config

CFG = ai_config.audiodrama_settings()


def built(tmp_path: Path, plan: DramaPlan, voices=None):
    script = ScriptParser().parse(FIXTURE.read_text(encoding="utf-8"))
    production = DramaProduction(tmp_path, TakeStudio(tmp_path, voices or FakeVoices()), SoundStudio(tmp_path, FakeSounds()))
    production.cast(script, plan)
    takes = asyncio.run(production.voice_all(script, {}))
    sounds = {c: SoundFile(str(tmp_path / f"{c}.wav"), 5.0) for c in plan.sounds}
    return script, takes, TimelineBuilder(CFG).build(script, plan, takes, sounds)


def sample_plan():
    return plan_from_dict(SAMPLE_PLAN)


def test_an_interruption_comes_in_before_the_last_word_of_the_line_it_cuts_off(tmp_path):
    script, takes, tl = built(tmp_path, sample_plan())
    placement = next(p for p in tl.placements if p.line_id == "L004")
    assert placement.type is InteractionType.HARD_INTERRUPTION and placement.mode == "overlap"
    assert placement.speech_at < placement.holder_end
    assert placement.holder_end - placement.speech_at == pytest.approx(placement.planned_s, abs=1e-6)
    assert CFG.timings["hard_interruption"].min_s <= placement.planned_s <= CFG.timings["hard_interruption"].max_s
    holder, entering = tl.voice("L003"), tl.voice("L004")
    assert holder.end > entering.at                      # both voices are heard together for a moment
    assert holder.cut_after is None                      # told unfinished: it is not cut by hand


def test_the_interrupted_voice_is_turned_down_only_while_the_other_speaks(tmp_path):
    _, _, tl = built(tmp_path, sample_plan())
    holder, entering = tl.voice("L003"), tl.voice("L004")
    assert len(holder.ducks) == 1
    start, end, drop = holder.ducks[0]
    assert start == pytest.approx(entering.at + CFG.mix.lead_pad_s) and end == holder.end and drop == CFG.timings["hard_interruption"].duck_holder_db
    assert tl.voice("L004").ducks == [] and tl.voice("L001").ducks == []


def test_a_normal_turn_follows_after_a_gap_and_a_continued_speech_after_its_pause(tmp_path):
    script, takes, tl = built(tmp_path, sample_plan())
    first, continued = tl.voice("L001"), tl.voice("L002")
    first_end = first.at + (takes["L001"].speech_end - first.offset)
    assert continued.at > first_end + 0.5 - 0.3        # the half second pause of the script comes before the next part
    placement = next(p for p in tl.placements if p.line_id == "L003")
    assert placement.mode == "gap" and CFG.timings["normal_turn"].min_s <= placement.planned_s <= CFG.timings["normal_turn"].max_s


def test_a_line_not_told_unfinished_is_cut_by_hand_at_the_trigger_word_as_the_fallback(tmp_path):
    plan = sample_plan()
    plan.interactions["L003"] = Interaction("L003", InteractionType.HARD_INTERRUPTION, "cuts in", trigger_text="می‌گرده")
    _, takes, tl = built(tmp_path, plan)
    holder = tl.voice("L002")
    word = takes["L002"].words[takes["L002"].word_index(None, "می‌گرده")]
    assert holder.cut_after == pytest.approx(word.end + CFG.mix.tail_pad_s - holder.offset)


def test_a_bed_runs_to_the_end_of_its_scene_and_an_event_holds_the_story_only_briefly(tmp_path):
    _, _, tl = built(tmp_path, sample_plan())
    bed = tl.beds[0]
    assert bed.cue_id == "C001" and bed.start == 0.0 and bed.duck_db == 8 and bed.end == pytest.approx(max(c.end for c in tl.voices()), abs=3.0)
    event = next(c for c in tl.clips if c.ref == "C002")
    assert event.at == 0.0 and tl.events[0] == (0.0, min(5.0, CFG.mix.event_block_max_s))
    assert tl.silences[0] == (CFG.mix.event_block_max_s, CFG.mix.event_block_max_s + 1.5)
    assert min(c.at for c in tl.voices()) >= CFG.mix.event_block_max_s + 1.5 - 0.05


def test_a_bed_that_ends_at_a_cue_that_does_not_exist_is_an_error(tmp_path):
    plan = sample_plan()
    plan.sounds["C001"] = SoundSpec("C001", "p", 5, role="bed", until="C999")
    with pytest.raises(Exception, match="C999"):
        built(tmp_path, plan)


def test_the_total_covers_everything_and_a_cue_without_a_sound_is_an_error(tmp_path):
    _, _, tl = built(tmp_path, sample_plan())
    assert tl.total >= max(c.end for c in tl.clips)
    plan = sample_plan()
    del plan.sounds["C002"]
    with pytest.raises(Exception, match="C002"):
        built(tmp_path, plan)


TWO_SCENES = FIXTURE.read_text(encoding="utf-8").split("پایانِ بخش اول")[0] + """
=====================================================================
صحنه ۲ — بعد
=====================================================================

راوی  «آروم»
  سه هفته بعد. یه خونه.

اپراتور  «کوتاه»
  بله؟
"""


def two_scene_world(tmp_path, plan=None):
    script = ScriptParser().parse(TWO_SCENES)
    plan = plan or sample_plan()
    production = DramaProduction(tmp_path, TakeStudio(tmp_path, FakeVoices()), SoundStudio(tmp_path, FakeSounds()))
    production.cast(script, plan)
    takes = asyncio.run(production.voice_all(script, {}))
    sounds = {c: SoundFile(str(tmp_path / f"{c}.wav"), 5.0) for c in plan.sounds}
    return script, takes, TimelineBuilder(CFG).build(script, plan, takes, sounds)


def test_a_new_scene_starts_after_the_silence_of_the_config_longest_before_a_jump_in_time(tmp_path):
    script, takes, tl = two_scene_world(tmp_path)
    last, first = tl.voice("L005"), tl.voice("L006")
    gap = first.at + (takes["L006"].speech_start - first.offset) - (last.at + takes["L005"].speech_end - last.offset)
    mix = CFG.mix
    assert mix.scene_gap_min_s <= tl.scene_gaps["S2"] <= mix.scene_gap_max_s and tl.scene_gaps["S2"] > mix.scene_gap_min_s     # the scene opens with the narrator: a jump
    assert gap >= tl.scene_gaps["S2"] - 1e-6 and any(abs(b - a - tl.scene_gaps["S2"]) < 1e-6 for a, b in tl.silences)


def test_a_normal_turn_after_a_long_line_is_held_for_a_beat(tmp_path):
    long_gap = CFG.mix.long_line_gap_extra_s
    script, takes, tl = built(tmp_path, sample_plan())
    base = next(p for p in tl.placements if p.line_id == "L003")
    script.line("L002").text += " " + " ".join(["word"] * CFG.mix.long_line_words)
    plan = sample_plan()
    again = TimelineBuilder(CFG).build(script, plan, takes, {c: SoundFile(str(tmp_path / f"{c}.wav"), 5.0) for c in plan.sounds})
    held = next(p for p in again.placements if p.line_id == "L003")
    assert held.planned_s == pytest.approx(base.planned_s + long_gap) and long_gap > 0


def test_the_gap_between_two_turns_is_a_short_natural_beat_measured_from_where_the_voice_is_last_heard():
    turn = CFG.timings["normal_turn"]
    assert 0.05 <= turn.min_s <= 0.15 and 0.4 <= turn.max_s <= 0.6 and "silence_tolerance" in turn.entering
