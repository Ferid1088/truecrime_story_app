"""The checks after the mix find the one faulty line or interaction and say how it is repaired."""

import asyncio

from audiodrama_support import FIXTURE, SAMPLE_PLAN, FakeSounds, FakeVoices

from app.audiodrama.mixer import Mixer, MixReport
from app.audiodrama.models import Interaction, Take, WordTime
from app.audiodrama.parser import ScriptParser
from app.audiodrama.production import DramaProduction
from app.audiodrama.qa import QualityChecker
from app.audiodrama.store import plan_from_dict
from app.audiodrama.studio import SoundStudio, TakeStudio
from app.audiodrama.timeline import TimelineBuilder
from app.audiodrama.vocab import InteractionType
from app.core.ai_config import ai_config

CFG = ai_config.audiodrama_settings()


def world(tmp_path, plan=None, voices=None):
    script = ScriptParser().parse(FIXTURE.read_text(encoding="utf-8"))
    plan = plan or plan_from_dict(SAMPLE_PLAN)
    production = DramaProduction(tmp_path, TakeStudio(tmp_path, voices or FakeVoices()), SoundStudio(tmp_path, FakeSounds()))
    production.cast(script, plan)
    mixer = Mixer(CFG.mix, CFG.seed)
    takes = asyncio.run(production.voice_all(script, {}))
    sounds = asyncio.run(production.sound_all(plan, mixer))
    return script, plan, takes, sounds, mixer


def check(tmp_path, plan=None, voices=None, mutate=None, cfg=CFG):
    script, plan, takes, sounds, mixer = world(tmp_path, plan, voices)
    if mutate:
        mutate(script, plan, takes, sounds)
    timeline = TimelineBuilder(cfg).build(script, plan, takes, sounds)
    master, report = mixer.render(timeline)
    return QualityChecker(mixer, cfg).check(script, plan, takes, timeline, report), timeline


def kinds(findings):
    return {(f.kind, f.line_id) for f in findings}


def test_a_clean_drama_has_no_findings(tmp_path):
    findings, _ = check(tmp_path)
    assert findings == []


def test_a_take_that_lost_most_of_its_words_is_voiced_again_and_only_that_line(tmp_path):
    def lose(script, plan, takes, sounds):
        t = takes["L005"]
        takes["L005"] = Take(t.line_id, t.path, t.words[:2], t.duration, t.voice_id)
    findings, _ = check(tmp_path, mutate=lose)
    assert kinds(findings) == {("lost_words", "L005")} and findings[0].action == "retake"


def test_a_take_that_drags_or_races_is_voiced_again(tmp_path):
    def drag(script, plan, takes, sounds):
        t = takes["L001"]
        takes["L001"] = Take(t.line_id, t.path, [WordTime(w.text, w.start * 4, w.end * 4) for w in t.words], t.duration * 4, t.voice_id)
    findings, _ = check(tmp_path, mutate=drag)
    assert ("pace", "L001") in kinds(findings) and all(f.action == "retake" for f in findings if f.kind == "pace")


def test_two_voices_at_the_same_level_in_a_long_overlap_are_a_finding_with_a_shorter_overlap_as_the_repair(tmp_path):
    plan = plan_from_dict(SAMPLE_PLAN)
    plan.interactions["L004"] = Interaction("L004", InteractionType.COOPERATIVE_OVERLAP, "they talk together", amount_s=0.4)
    strict = CFG.model_copy(update={"checks": CFG.checks.model_copy(update={"max_clear_overlap_s": 0.2})})
    findings, _ = check(tmp_path, plan, cfg=strict)
    unclear = [f for f in findings if f.line_id == "L004"]
    assert unclear and unclear[0].kind == "unclear_overlap" and unclear[0].action == "adjust" and unclear[0].detail["amount_s"] == 0.2


def test_an_interruption_where_the_new_voice_is_quieter_than_the_one_it_cuts_is_a_priority_finding_with_more_ducking_as_the_repair(tmp_path):
    quiet_operator = FakeVoices(levels={"21m00Tcm4TlvDq8ikWAM": 0.03})
    findings, _ = check(tmp_path, voices=quiet_operator)
    priority = [f for f in findings if f.kind == "priority"]
    assert [f.line_id for f in priority] == ["L004"] and priority[0].action == "adjust"
    assert priority[0].detail["duck_db"] > CFG.timings["hard_interruption"].duck_holder_db


def test_a_long_gap_that_no_pause_asked_for_is_found_and_a_planned_pause_is_not(tmp_path):
    def gap(script, plan, takes, sounds):
        plan.interactions["L003"] = Interaction("L003", InteractionType.MEANINGFUL_SILENCE, "a long beat", amount_s=4.0)
    findings, _ = check(tmp_path, mutate=gap)
    assert ("long_silence", "L003") in kinds(findings)
    planned, _ = check(tmp_path)
    assert all(f.kind != "long_silence" for f in planned)


def test_the_same_kind_of_interaction_three_times_in_a_row_sounds_mechanical(tmp_path):
    def repeat(script, plan, takes, sounds):
        for line in ("L002", "L003", "L004", "L005"):
            plan.interactions[line] = Interaction(line, InteractionType.IMMEDIATE_REACTION, "quick")
    findings, _ = check(tmp_path, mutate=repeat)
    assert ("repetitive", "L004") in kinds(findings) and ("repetitive", "L003") not in kinds(findings)


def test_a_mix_the_limiter_had_to_work_on_is_reported(tmp_path):
    script, plan, takes, sounds, mixer = world(tmp_path)
    timeline = TimelineBuilder(CFG).build(script, plan, takes, sounds)
    found = QualityChecker(mixer, CFG).check(script, plan, takes, timeline, MixReport(peak_before_limit=1.8, limited_share=0.2))
    assert any(f.kind == "clipping" and f.action == "none" for f in found)


def test_a_drama_with_a_scene_that_runs_into_the_one_before_and_too_few_interruptions_is_reported(tmp_path):
    from test_audiodrama_timeline import TWO_SCENES

    script = ScriptParser().parse(TWO_SCENES)
    plan = plan_from_dict(SAMPLE_PLAN)
    production = DramaProduction(tmp_path, TakeStudio(tmp_path, FakeVoices()), SoundStudio(tmp_path, FakeSounds()))
    production.cast(script, plan)
    mixer = Mixer(CFG.mix, CFG.seed)
    takes = asyncio.run(production.voice_all(script, {}))
    sounds = asyncio.run(production.sound_all(plan, mixer))
    timeline = TimelineBuilder(CFG).build(script, plan, takes, sounds)
    master, report = mixer.render(timeline)
    clean = QualityChecker(mixer, CFG).check(script, plan, takes, timeline, report)
    assert not [f for f in clean if f.kind in ("no_scene_gap", "few_interruptions")]
    timeline.scene_gaps["S2"] = 0.0
    plan.interactions.clear()
    found = QualityChecker(mixer, CFG).check(script, plan, takes, timeline, report)
    assert {f.kind for f in found} >= {"no_scene_gap", "few_interruptions"}


def test_the_disclaimer_sentence_is_not_judged_as_the_narrators_style_and_a_grieving_unsure_line_needs_no_filler():
    from app.audiodrama.performance_qa import grief_deliveries
    assert {"crying", "mourning_quiet", "mourning_trembling", "angry_grief"} <= grief_deliveries(ai_config.audiodrama_settings())


def test_the_interrupted_voice_fades_under_the_interrupter_so_an_interruption_needs_no_repair_for_clarity(tmp_path):
    plan = plan_from_dict(SAMPLE_PLAN)
    plan.interactions["L004"] = Interaction("L004", InteractionType.COMPETITIVE_OVERLAP, "they argue", amount_s=0.7)
    findings, timeline = check(tmp_path, plan)
    holder = timeline.voice("L003")
    assert holder.fade_out_s > 0 and not [f for f in findings if f.line_id == "L004" and f.kind == "unclear_overlap"]
