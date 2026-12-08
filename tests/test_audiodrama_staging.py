"""Scenes made from cards: the kit (bed, spot, background voices) in the first seconds, the transitions by the numbers of the config, the music, the library that never regenerates."""

import asyncio
import copy

import numpy as np
import pytest
from audiodrama_plan_support import CFG, POOL, good_cards, parsed
from audiodrama_support import RATE, FakeSounds, FakeVoices

from app.audiodrama.cards import cards_from_list
from app.audiodrama.casting import CastingAllocator
from app.audiodrama.dialogue import ScreenplayBuilder
from app.audiodrama.library import LocationLibrary
from app.audiodrama.mixer import Mixer
from app.audiodrama.models import DramaPlan
from app.audiodrama.music import MotifLibrary
from app.audiodrama.parser import ScriptParser
from app.audiodrama.production import DramaProduction
from app.audiodrama.staging_qa import StagingChecker
from app.audiodrama.studio import SoundStudio, TakeStudio
from app.audiodrama.timeline import TimelineBuilder
from app.audiodrama.transitions import SpotCue, TransitionPlanner, kits_from_cards

CAST, _ = parsed()


def four_cards():
    rows = good_cards()
    back = copy.deepcopy(rows[1])
    back.update(id="act2-2", act="act2", transition_in={"type": "to_present", "motif": "present"}, time_gap=True, narrator_line="سه هفته بعد")
    back["anchors"][0].update(id="act2-2.a1", refs=["act2.s2"])
    return cards_from_list(rows + [back], CFG)


def body(card):
    a, b = card.speaking[0], card.speaking[1] if len(card.speaking) > 1 else card.speaking[0]
    return f"{a}  «x»\n  one two three four.\n\n{b}  «x»\n  five six seven.\n"


def staged(tmp_path, cards=None):
    cards = cards or four_cards()
    casting = CastingAllocator(CFG).allocate(CAST, cards, POOL)
    script = ScriptParser(CFG).parse(ScreenplayBuilder(CFG, "fa", CAST, casting).build("x", cards, [body(c) for c in cards]), "fa")
    kits = kits_from_cards(cards)
    for scene in script.scenes:
        kit = kits[scene.id]
        if not kit.bridge:
            kit.spots = [SpotCue(kit.suggested[0], next(i.id for i in scene.items if "five" in getattr(i, "text", "")), "after", "five")]
    production = DramaProduction(tmp_path, TakeStudio(tmp_path, FakeVoices()), SoundStudio(tmp_path, FakeSounds()))
    production.cast(script, DramaPlan())
    takes = asyncio.run(production.voice_all(script, {}))
    walla = asyncio.run(production.voice_walla(script, kits, casting))
    mixer = Mixer(CFG.mix, CFG.seed, CFG.loudness)
    sounds = asyncio.run(production.kit_sounds(kits, mixer))
    tl = TimelineBuilder(CFG).build(script, DramaPlan(), takes, sounds, kits, walla)
    return script, kits, tl, mixer, casting


def test_each_scene_has_its_bed_before_the_first_voice_and_background_voices_in_the_first_15_seconds_and_a_spot_only_where_a_line_gave_it(tmp_path):
    _, kits, tl, _, _ = staged(tmp_path)
    assert StagingChecker(CFG).check(tl, kits) == [] or {f.kind for f in StagingChecker(CFG).check(tl, kits)} == {"music_count"}
    for scene_id, kit in kits.items():
        mark = tl.marks[scene_id]
        assert mark.bed_start == mark.start and mark.first_voice - mark.bed_start >= min(CFG.transitions[kit.transition if scene_id != "S1" else "opening"].bed_lead_s, CFG.mix.min_bed_lead_s) - 0.01
        assert len(mark.walla) == 2 and len(mark.spots) == 1 and mark.spots[0].line_id == kit.spots[0].line_id


def test_a_scene_without_its_bed_or_background_voice_fails_the_staging_check(tmp_path):
    cards = four_cards()
    script, kits, tl, mixer, _ = staged(tmp_path, cards)
    tl.marks["S2"].bed_start = None
    tl.marks["S2"].walla.clear()
    kinds = {f.kind for f in StagingChecker(CFG).check(tl, kits)}
    assert {"kit_bed", "kit_walla"} <= kinds


def test_a_change_of_the_time_layer_without_its_transition_fails(tmp_path):
    _, kits, tl, _, _ = staged(tmp_path)
    kits["S3"].transition = "same_time_new_place"
    assert "transition_type" in {f.kind for f in StagingChecker(CFG).check(tl, kits)}


def test_the_silence_from_the_last_voice_of_a_scene_to_the_first_voice_of_the_next_is_short_and_a_jump_in_time_may_pause_a_little_longer(tmp_path):
    _, kits, tl, _, _ = staged(tmp_path)
    plan = TransitionPlanner(CFG)
    for before, after in (("S1", "S2"), ("S2", "S3"), ("S3", "S4")):
        heard = tl.marks[after].first_voice - tl.marks[before].end
        cap = tl.scene_caps[after]
        assert 0 <= heard <= cap + 0.05 and cap in (CFG.mix.max_scene_gap_s, CFG.mix.max_marked_scene_gap_s)
        assert plan.gap_after(kits[before], kits[after])[2] >= tl.scene_gaps[after]       # the recipe's silence was shortened, never lengthened
    assert tl.scene_caps["S3"] == CFG.mix.max_marked_scene_gap_s


def test_to_past_begins_inside_a_conversation_at_40_percent_and_rises_over_1_5_seconds(tmp_path):
    _, kits, tl, mixer, _ = staged(tmp_path)
    mark = tl.marks["S3"]
    first = next(c for c in tl.voices() if abs(c.at + 0.2 - mark.first_voice) < 0.05 or c.at <= mark.first_voice <= c.at + 0.5)
    assert CFG.mix.min_bed_lead_s - 0.01 <= mark.first_voice - mark.start <= CFG.transitions["to_past"].bed_lead_s + 0.01      # the signature cue plays first, then the conversation is already running
    assert first.fade_in_s == CFG.transitions["to_past"].rise_s and first.fade_in_from == CFG.transitions["to_past"].first_level
    signal = mixer.signal(first)
    rms = lambda a, b: float(np.sqrt(np.mean(signal[int(a * RATE):int(b * RATE)] ** 2)))      # noqa: E731
    assert len(signal) > int(1.2 * RATE) and rms(0.1, 0.25) < 0.6 * rms(0.95, 1.15)       # the take is a little shorter than before: the language's tempo plays it faster
    assert any(name == CFG.transitions["to_past"].signature and a == pytest.approx(mark.start) for name, a, _ in mark.music)


def test_to_present_fades_the_past_voice_leaves_a_room_tone_silence_and_plays_the_signature(tmp_path):
    script, kits, tl, mixer, _ = staged(tmp_path)
    last_past = [c for c in tl.voices() if c.at < tl.marks["S3"].end][-1]
    assert last_past.fade_out_s > 0 and last_past.fade_out_s <= CFG.transitions["to_present"].fade_s
    mark = tl.marks["S4"]
    recipe_signature = CFG.transitions["to_present"].signature
    assert any(name == recipe_signature and a == pytest.approx(mark.start) for name, a, _ in mark.music)
    recipe = CFG.transitions["to_present"]
    assert CFG.mix.min_bed_lead_s - 0.01 <= mark.first_voice - mark.start <= recipe.bed_lead_s + recipe.first_voice_delay_s + 0.01
    master, report = mixer.render(tl)
    assert report.digital_gaps == []                                         # silence is room tone, never digital zero


def test_the_past_scene_is_a_little_louder(tmp_path):
    _, _, tl, _, _ = staged(tmp_path)
    past = [c for c in tl.voices() if tl.marks["S3"].start <= c.at < tl.marks["S3"].end]
    assert all(c.gain_db >= CFG.time_layers.past.level_db - 1e-9 for c in past)


def test_a_background_voice_is_not_in_the_scenes_speaking_cast_and_never_ducks_the_beds(tmp_path):
    script, kits, tl, _, casting = staged(tmp_path)
    walla = [c for c in tl.clips if c.kind == "walla"]
    assert walla and all(c.track not in {i.speaker for s in script.scenes if s.id == c.ref.split(":")[0] for i in s.items if hasattr(i, "speaker")} for c in walla)
    assert all(c not in tl.voices() for c in walla) and all(c.perspective in ("far", "next_room") for c in walla)


def test_the_theme_opens_the_drama_and_closes_it(tmp_path):
    _, _, tl, _, _ = staged(tmp_path)
    assert tl.marks["S1"].music[0][0] == CFG.entry.theme_open and any(c.ref == "theme_close" for c in tl.clips)


def test_the_library_returns_the_identical_file_twice_and_generates_nothing_the_second_time(tmp_path):
    sounds = FakeSounds()
    studio = SoundStudio(tmp_path, sounds)
    library, motifs = LocationLibrary(studio, CFG), MotifLibrary(studio, CFG)
    first = asyncio.run(library.files({"courtroom": {"door_heavy", "gavel"}}))
    calls = len(sounds.prompts)
    second = asyncio.run(library.files({"courtroom": {"door_heavy", "gavel"}}))
    assert first == second and len(sounds.prompts) == calls and set(first) == {"bed:courtroom", "spot:courtroom:door_heavy", "spot:courtroom:gavel"}
    with_crowd = asyncio.run(library.files({"courtroom": {"gavel"}}, {"courtroom"}))
    assert set(with_crowd) == {"bed:courtroom", "murmur:courtroom", "spot:courtroom:gavel"}
    m1, m2 = asyncio.run(motifs.files({"past", "sting"})), asyncio.run(motifs.files({"past", "sting"}))
    assert m1 == m2 and len(sounds.prompts) == calls + 3
    assert any(p[2] for p in sounds.prompts if "guitar" in p[0])                       # a looping underscore is made as a loop
