"""The background serves the scene (owner's listening of Test 2: too messy, too loud, sounds repeating without a reason): a spot only at the line that gives it a reason, once per scene and not again in the next
scene of the place, one quiet bed per scene, a murmur only where people are about, music only at the places the config allows and quiet under speech, every library sound heard and identified by the listener
model (babble and unclear sounds rejected and made again or dropped), and the numbers of all that in the report."""

import asyncio
import json

import pytest
from audiodrama_plan_support import CFG
from audiodrama_support import FakeGen, FakeSounds, FakeVoices
from test_audiodrama_staging import four_cards, staged

from app.audiodrama.listener import SoundListener, VerifiedSounds, judge
from app.audiodrama.mixer import Mixer
from app.audiodrama.models import DramaPlan, SoundSpec
from app.audiodrama.production import DramaProduction
from app.audiodrama.report import DramaReport
from app.audiodrama.spots import SpotPlanner, SpotRulesChecker
from app.audiodrama.staging_qa import StagingChecker
from app.audiodrama.studio import SoundStudio, TakeStudio
from app.audiodrama.timeline import TimelineBuilder
from app.audiodrama.transitions import SpotCue, assign_peak, kits_from_cards


def proposals(script, kits, rows):
    kept, rejected = SpotRulesChecker(CFG).keep(kits, script, rows)
    return kept, [r["rejected"] for r in rejected]


def scene_lines(script, scene_id):
    """The lines of a scene: the first holds "one two three four", the second "five six seven" (the disclaimer line before them is not returned)."""
    return [i for s in script.scenes if s.id == scene_id for i in s.items if hasattr(i, "speaker") and ("one" in i.text or "five" in i.text)]


def test_a_spot_is_kept_only_when_its_quote_is_in_its_line_and_every_other_proposal_is_rejected_with_a_reason(tmp_path):
    script, kits, *_ = staged(tmp_path)
    for kit in kits.values():
        kit.spots = []
    first = scene_lines(script, "S1")[0].id
    place = CFG.sound.locations[kits["S1"].location].spots
    a, b, c = list(place)[:3]
    rows = [{"scene": "S1", "spot": a, "line": first, "when": "before", "quote": "one two", "source": "line"},
            {"scene": "S1", "spot": b, "line": first, "when": "after", "quote": "not in the line", "source": "line"},
            {"scene": "S1", "spot": "no_such_spot", "line": first, "when": "after", "quote": "one", "source": "line"},
            {"scene": "S1", "spot": c, "line": "L999", "when": "after", "quote": "one", "source": "line"},
            {"scene": "S1", "spot": c, "line": first, "when": "later", "quote": "one", "source": "line"},
            {"scene": "S1", "spot": a, "line": first, "when": "after", "quote": "one", "source": "line"},
            {"scene": "S1", "spot": c, "line": first, "when": "after", "quote": "one", "source": "card"}]
    kept, why = proposals(script, kits, rows)
    assert [(k.spot, k.when) for k in kept["S1"]] == [(a, "before")]
    assert why == ["the quoted words are not in the line", "not a spot of the place's library", "the line is not in the scene", f"when 'later' is not one of {CFG.staging.spots.whens}",
                   "the spot is already in the scene", "the quoted words are not in the card's movements"]


def test_a_scene_never_has_more_spots_than_the_config_allows(tmp_path):
    script, kits, *_ = staged(tmp_path)
    first = scene_lines(script, "S1")[0].id
    names = list(CFG.sound.locations[kits["S1"].location].spots)
    rows = [{"scene": "S1", "spot": n, "line": first, "when": "after", "quote": "one", "source": "line"} for n in names]
    kept, why = proposals(script, kits, rows)
    assert len(kept["S1"]) == CFG.staging.spots.max_per_scene and why.count("more spots than the scene may have") == len(names) - CFG.staging.spots.max_per_scene


def test_the_same_spot_is_not_repeated_in_the_next_scene_of_the_same_place_unless_the_cards_movements_ask_for_it(tmp_path):
    cards = four_cards()
    cards[1].location, cards[1].spots = cards[0].location, list(cards[0].spots)
    script, kits, *_ = staged(tmp_path, cards)
    spot = next(iter(CFG.sound.locations[kits["S1"].location].spots))
    rows = [{"scene": s, "spot": spot, "line": scene_lines(script, s)[0].id, "when": "after", "quote": "one", "source": "line"} for s in ("S1", "S2")]
    kept, why = proposals(script, kits, rows)
    assert [k.spot for k in kept["S1"]] == [spot] and kept["S2"] == [] and "same spot was in the scene before" in why[0]
    kits["S2"].movements = ["one man comes in"]
    rows[1].update(source="card", quote="one man")
    kept, _ = proposals(script, kits, rows)
    assert [k.spot for k in kept["S2"]] == [spot]


def test_a_spot_stands_before_during_or_after_its_line(tmp_path):
    script, kits, tl, *_ = staged(tmp_path)
    cue = kits["S1"].spots[0]
    assert tl.marks["S1"].spots[0].at == pytest.approx(tl.voice(cue.line_id).end)               # the staged() cue is "after"
    kits["S1"].spots = [SpotCue(cue.spot, cue.line_id, "before", "five")]
    before = _rebuild(tmp_path, script, kits).marks["S1"].spots[0]
    line = tl.voice(cue.line_id)
    assert before.at < line.at and before.at + before.length >= line.at - 0.01
    kits["S1"].spots = [SpotCue(cue.spot, cue.line_id, "during", "five")]
    assert _rebuild(tmp_path, script, kits).marks["S1"].spots[0].at == pytest.approx(line.at + CFG.mix.lead_pad_s)


def _rebuild(tmp_path, script, kits):
    """The timeline of the same script again with changed kits."""
    production = DramaProduction(tmp_path, TakeStudio(tmp_path, FakeVoices()), SoundStudio(tmp_path, FakeSounds()))
    production.cast(script, DramaPlan())
    takes = asyncio.run(production.voice_all(script, {}))
    sounds = asyncio.run(production.kit_sounds(kits, Mixer(CFG.mix, CFG.seed, CFG.loudness)))
    return TimelineBuilder(CFG).build(script, DramaPlan(), takes, sounds, kits, {})


def test_a_murmur_lies_under_a_scene_only_where_the_card_has_people_about(tmp_path):
    cards = four_cards()
    cards[0].location = "police_office"
    cards[1].location, cards[1].spots = "police_office", list(cards[0].spots)
    cards[1].entry_walla = []
    cards[1].entry_walla_reason = "an empty room"
    script, kits, tl, *_ = staged(tmp_path, cards)
    assert tl.marks["S1"].murmur and not tl.marks["S2"].murmur
    murmurs = [b for b in tl.beds if b.cue_id.startswith("murmur:")]
    beds = {b.cue_id.split(":")[1]: b for b in tl.beds if b.cue_id.startswith("bed:")}
    assert [b.cue_id for b in murmurs] == ["murmur:S1"] and murmurs[0].gain_db == pytest.approx(beds["S1"].gain_db + CFG.staging.murmur_offset_db)


def test_there_is_one_bed_per_scene_and_it_sits_at_the_quiet_level(tmp_path):
    _, kits, tl, *_ = staged(tmp_path)
    beds = [b for b in tl.beds if b.cue_id.startswith("bed:")]
    assert len(beds) == len([k for k in kits.values() if not k.bridge])
    assert all(b.gain_db == pytest.approx(CFG.sound.gain_db("bed", CFG.loudness.target_lufs)) for b in beds) and CFG.sound.levels_lu["bed"] <= -22


def test_music_is_no_underscore_under_dialogue_the_peak_is_one_quiet_cue_and_an_act_swell_stands_in_the_gap(tmp_path):
    script, kits, tl, mixer, _ = staged(tmp_path)
    assert not any(b.cue_id.startswith("grief:") for b in tl.beds)
    records = [{"line": scene_lines(script, "S2")[1].id, "out": {"T": 0.8, "G": 0.8}}, {"line": scene_lines(script, "S1")[0].id, "out": {"T": 0.1, "G": 0.2}}]
    assert assign_peak(kits, script, records, CFG) == records[0]["line"] and kits["S2"].peak_line == records[0]["line"] and not kits["S1"].peak_line
    assert assign_peak(kits, script, [{"line": records[1]["line"], "out": {"T": 0.1, "G": 0.2}}], CFG) == ""
    for kit in kits.values():
        kit.peak_line = ""
    kits["S2"].peak_line = records[0]["line"]
    rebuilt = _rebuild(tmp_path, script, kits)
    peak = [b for b in rebuilt.beds if b.cue_id.startswith("peak:")]
    assert len(peak) == 1 and peak[0].gain_db == pytest.approx(CFG.sound.gain_db("music", CFG.loudness.target_lufs, CFG.staging.music.under_speech_lu))
    swell = [b for b in rebuilt.beds if b.cue_id.startswith("closing:")]
    assert [b.cue_id for b in swell] == [f"closing:{s}" for s, k in kits.items() if k.act_end and s != list(kits)[-1] and not k.bridge]
    assert all(rebuilt.marks[b.cue_id.split(":")[1]].end == pytest.approx(b.start) for b in swell)


def test_the_listener_judges_a_spot_a_bed_and_a_murmur_by_what_each_must_be():
    spot = {"speech": "none", "music": False, "identifiable": True, "distinct_events": True, "matches": True}
    assert judge("spot", spot)[0] and not judge("bed", spot)[0]
    assert not judge("spot", {**spot, "speech": "indistinct"})[0] and judge("murmur", {**spot, "speech": "indistinct"})[0]
    assert not judge("murmur", {**spot, "speech": "intelligible"})[0] and not judge("spot", {**spot, "music": True})[0]
    assert "not identifiable" in judge("spot", {**spot, "identifiable": False})[1] and "not the intended" in judge("spot", {**spot, "matches": False})[1]


def listener_with(answers, tmp_path=None):
    gen = FakeGen(plan=answers)
    return SoundListener(gen=gen), gen


def test_a_rejected_sound_is_made_again_and_dropped_when_every_attempt_is_rejected_and_a_heard_sound_is_not_heard_twice(tmp_path):
    good = {"heard": "a door", "speech": "none", "music": False, "identifiable": True, "distinct_events": True, "matches": True}
    bad = {"heard": "babble", "speech": "indistinct", "music": False, "identifiable": False, "distinct_events": False, "matches": False}
    sounds = FakeSounds()
    spec = SoundSpec(cue_id="spot:police_office:door_close", prompt="A heavy office door closes.", seconds=1.0)
    listener, gen = listener_with([bad, good])
    verified = VerifiedSounds(SoundStudio(tmp_path, sounds), listener)
    path = asyncio.run(verified.sound(spec))
    assert path is not None and len(sounds.prompts) == 2 and [h.accepted for h in verified.checks] == [False, True] and [h.variant for h in verified.checks] == [0, 1]
    calls = len(gen.calls)
    again = VerifiedSounds(SoundStudio(tmp_path, sounds), SoundListener(gen=gen))
    assert asyncio.run(again.sound(spec)) == path and len(gen.calls) == calls and len(sounds.prompts) == 2
    dropped = VerifiedSounds(SoundStudio(tmp_path / "other", sounds), listener_with([bad])[0])
    assert asyncio.run(dropped.sound(spec)) is None and len(dropped.checks) == CFG.sound.listener.max_attempts


def test_music_is_not_sent_to_the_listener(tmp_path):
    listener, gen = listener_with([{}])
    verified = VerifiedSounds(SoundStudio(tmp_path, FakeSounds()), listener)
    assert asyncio.run(verified.sound(SoundSpec(cue_id="motif:grief", prompt="slow strings", seconds=1.0, role="bed", kind="music"))) is not None and gen.calls == []


def test_the_spot_planner_places_what_the_model_proposes_within_the_rules_and_keeps_the_plan_for_a_second_mix(tmp_path):
    script, kits, *_ = staged(tmp_path)
    for kit in kits.values():
        kit.spots = []
    line = scene_lines(script, "S1")[0].id
    spot = next(iter(CFG.sound.locations[kits["S1"].location].spots))
    gen = FakeGen(plan={"spots": [{"scene": "S1", "spot": spot, "line": line, "when": "during", "quote": "one", "source": "line", "reason": "x"},
                                  {"scene": "S1", "spot": spot, "line": line, "when": "after", "quote": "one", "source": "line", "reason": "twice"}]})
    planner = SpotPlanner(gen=gen)
    rejected = asyncio.run(planner.plan(kits, script, tmp_path / "spots.json"))
    assert [c.spot for c in kits["S1"].spots] == [spot] and len(rejected) == 1 and all(not k.spots for s, k in kits.items() if s != "S1")
    assert len(gen.calls) == 1 and "lines" in gen.calls[0][1]["scenes"][0] and gen.calls[0][1]["max_spots_per_scene"] == CFG.staging.spots.max_per_scene
    asyncio.run(SpotPlanner(gen=gen).plan(kits, script, tmp_path / "spots.json"))
    assert len(gen.calls) == 1 and json.loads((tmp_path / "spots.json").read_text())["kept"]["S1"][0]["quote"] == "one"


def test_the_staging_check_flags_a_spot_twice_in_a_scene_and_a_spot_again_in_the_next_scene_of_the_place(tmp_path):
    cards = four_cards()
    cards[1].location, cards[1].spots = cards[0].location, list(cards[0].spots)
    _, kits, tl, *_ = staged(tmp_path, cards)
    assert StagingChecker(CFG).spots("S1", kits["S1"], tl.marks["S1"], None) == []
    spot = kits["S1"].spots[0].spot
    kits["S2"].spots = [SpotCue(spot, kits["S2"].spots[0].line_id, "after", "five")]
    tl.marks["S2"].spots[0].spot = spot
    assert any("again after the scene" in f.message for f in StagingChecker(CFG).spots("S2", kits["S2"], tl.marks["S2"], kits["S1"]))
    tl.marks["S1"].spots.append(tl.marks["S1"].spots[0])
    assert any("twice in the scene" in f.message for f in StagingChecker(CFG).spots("S1", kits["S1"], tl.marks["S1"], None))


def test_the_report_counts_spots_repeats_the_motivated_share_and_the_music_under_speech(tmp_path):
    from types import SimpleNamespace
    script, kits, tl, mixer, _ = staged(tmp_path)
    cards = four_cards()
    result = SimpleNamespace(timeline=tl, sound_checks=[])
    rows = {r["metric"]: r for r in DramaReport(CFG, "fa")._staging(result, script, cards)}
    spots = rows["spots per scene (most)"]
    assert spots["value"] == 1 and spots["verdict"] == "pass"
    assert rows["spot repeats (in a scene, or in the next scene of the same place)"]["value"] == 0
    share = rows["spots with a reason in their line, placed at that line (share)"]
    assert share["value"] == 1.0 and share["verdict"] == "pass"
    tl.marks["S1"].spots[0].quote = "words that no line has"
    bad = {r["metric"]: r for r in DramaReport(CFG, "fa")._staging(result, script, cards)}["spots with a reason in their line, placed at that line (share)"]
    assert bad["value"] == pytest.approx(3 / 4) and bad["verdict"] == "fail"
    assert rows["library sounds heard by the listener"]["verdict"] == "not measured"


def test_the_card_may_have_no_spot_at_all(tmp_path):
    cards = kits_from_cards(four_cards())
    assert all(k.spots == [] for k in cards.values()) and all(k.suggested for k in cards.values())


def test_the_music_under_speech_counts_only_the_moments_someone_speaks_so_a_cue_in_a_pause_is_not_measured(tmp_path):
    from app.audiodrama.timeline import Timeline
    script, kits, tl, mixer, _ = staged(tmp_path)
    music = Timeline(clips=tl.clips, beds=[b for b in tl.beds if b.kind == "music"], total=tl.total)
    speaking = mixer.beds_lufs_while_speaking(music)
    whole = mixer.layer_levels(music)["beds_lufs"]
    assert speaking is None or speaking < whole - 3
    pause_only = Timeline(clips=tl.clips, beds=[b for b in tl.beds if b.cue_id.startswith("closing:")], total=tl.total)
    assert mixer.beds_lufs_while_speaking(pause_only) < mixer.layer_levels(pause_only)["beds_lufs"] - 2
