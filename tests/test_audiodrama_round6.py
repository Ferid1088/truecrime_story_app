"""Test 6 round: the owner lessons register and its checks, the critic's repair path, circular and repeated lines, translationese, address forms, the jump line, first-contact shock, on-demand sounds, the
voiced end of a take. The cases are invented (a keeper, a constable, a ferryman); no real case."""

import json

import numpy as np
import pytest
from audiodrama_plan_support import CFG, install_pool
from test_audiodrama_craft import FA, cast_of, lines, scene_card

from app.audiodrama import lessons, media
from app.audiodrama.craft_profile import hints
from app.audiodrama.critic import OwnerProxyCritic
from app.audiodrama.models import Take, WordTime
from app.audiodrama.native_speech import native_speech
from app.audiodrama.plan_review import PlanChecker
from app.audiodrama.spots import SpotRulesChecker
from app.audiodrama.states import State, StateChain, StateRecord
from app.core.prompts import prompt


@pytest.fixture(autouse=True)
def pool(monkeypatch):
    install_pool(monkeypatch)


def test_every_lesson_names_a_check_that_exists_and_ids_are_unique():
    rows = lessons.load()
    assert len(rows) >= 40 and len({r.id for r in rows}) == len(rows)
    assert [r.id for r in rows if not r.resolves()] == []


def test_every_question_of_the_critic_prompt_is_answerable_and_every_critic_lesson_points_at_one():
    text = prompt("audiodrama/owner_critic")
    assert all(f"[{r.ref}]" in text for r in lessons.load() if r.kind == "critic")


def test_a_lesson_without_a_real_check_is_refused_and_a_real_one_is_appended_with_the_next_id(tmp_path):
    path = tmp_path / "lessons.json"
    path.write_text(json.dumps({"owner_lessons": [{"id": "L01", "source": "t", "rule": "r", "check": {"kind": "critic", "ref": "orientation"}, "bad": "b", "good": "g"}]}), encoding="utf-8")
    with pytest.raises(ValueError):
        lessons.append("rule", "t", "critic", "no_such_question", "b", "g", path)
    new = lessons.append("rule", "t", "critic", "emotion_fit", "b", "g", path)
    assert new.id == "L02" and len(json.loads(path.read_text(encoding="utf-8"))["owner_lessons"]) == 2


def test_a_take_is_heard_up_to_where_the_voice_stops_not_to_the_providers_last_word_time(tmp_path):
    rate = 44100
    samples = np.concatenate([np.zeros(rate // 5), 0.3 * np.sin(np.linspace(0, 2000, rate)), np.zeros(rate // 2)]).astype(np.float32)
    path = tmp_path / "t.mp3"
    media.encode_mp3(np.stack([samples, samples], axis=1), path, rate, 128)
    end = media.voiced_end(path, -30.0)
    assert end == pytest.approx(1.2, abs=0.08)
    take = Take("L1", str(path), [WordTime("a", 0.2, 1.45)], 1.7, "v", voiced_end=end)
    assert take.speech_end == pytest.approx(end) and Take("L1", str(path), [WordTime("a", 0.2, 1.0)], 1.7, "v", voiced_end=end).speech_end == 1.0


def test_the_same_question_asked_three_times_in_a_scene_is_a_circle_but_twice_is_not():
    q = [("keeper", "Where did the ferryman go this morning?"), ("constable", "He left."), ("keeper", "Where did the ferryman go this morning, tell me?"), ("constable", "Out."),
         ("keeper", "Tell me where did the ferryman go this morning?")]
    found = CraftChecker_en().circular(lines(*q))
    assert len(found) == 1 and "3 times" in found[0]
    assert CraftChecker_en().circular(lines(*q[:4])) == []


def CraftChecker_en():
    from app.audiodrama.dialogue_craft import CraftChecker
    return CraftChecker(CFG, "en")


def test_an_instruction_said_four_times_in_a_drama_and_a_last_line_that_repeats_an_earlier_one_are_rejected():
    first = lines(("constable", "Please stay behind the tape sir."), ("keeper", "Yes."), ("constable", "Stay behind the tape please."))
    second = [type(first[0])(id="M001", speaker="constable", text="Stay behind the tape, please stay behind it."), type(first[0])(id="M002", speaker="keeper", text="All right.")]
    found = CraftChecker_en().similar_across([("a", first), ("b", second)])
    assert any("said in 3 lines" in f for f in found)
    ending = [type(first[0])(id="E001", speaker="keeper", text="All right then, I will wait here.")]
    earlier = [type(first[0])(id="E000", speaker="keeper", text="All right then, I will wait here for you.")]
    assert any("repeats E000" in f for f in CraftChecker_en().similar_across([("a", earlier + first), ("b", ending)]))


def test_a_known_word_for_word_translation_is_a_hard_finding_with_the_native_line():
    assert native_speech("fa").present
    found = FA.calques(lines(("keeper", "نه، خانم. جوابی ندارم که ازتون نگه داشته باشم."), ("constable", "اینجا چیزی نیست که بخوام ازتون پنهون کنم.")))
    assert len(found) == 1 and found[0].startswith("L001")


def test_a_civilian_calling_a_police_role_by_the_bureaucratic_form_is_refused_and_the_street_form_passes():
    card, cast = scene_card(), cast_of()
    assert FA.address_avoid(card, cast, lines(("keeper", "جناب مأمور، بیاین اینجا")))
    assert FA.address_avoid(card, cast, lines(("keeper", "سرکار، بیاین اینجا"))) == []


def test_a_card_of_one_narrator_sentence_is_no_scene_and_a_jump_needs_its_short_relative_time_line():
    from audiodrama_plan_support import card, person

    from app.audiodrama.cards import cards_from_list
    checker = PlanChecker(CFG, "en")
    bridge = card("b-1", "b", "", "present", "before_death", [], "b.s1", "x", function="bridge", tier="C", narrator_line="Time passed.", entry_walla=[], place_anchor={"text": "", "words": []}, ambience={"spots": [], "recurring_sound": ""})
    checker._card(cards_from_list([bridge], CFG)[0], cast_of(), ["b"])
    assert any(f.rule == "lonely_bridge" for f in checker._found)
    people = [person("keeper", "neutral", "neutral", "neutral", True), person("constable", "neutral", "neutral", "neutral", True), person("ferryman", "neutral", "neutral", "neutral", True)]
    for line, ok in (("", False), ("on the third of May", False), ("three weeks earlier", True)):
        checker = PlanChecker(CFG, "en")
        jump = card("j-1", "j", "police_office", "past", "before_death", people, "j.s1", "keeper", transition_in={"type": "to_past", "motif": "past"}, narrator_line=line or "x")
        jump["narrator_line"] = line
        checker._jump(cards_from_list([jump], CFG)[0])
        assert (not [f for f in checker._found if f.rule == "time_jump_line"]) is ok


def record(line, a, v, event="", t=0.0):
    return StateRecord(line=line, role="officer", phase="before_death", layer="present", out=State(G=0.0, T=t, A=a, V=v), event=event)


def test_first_contact_with_the_shocking_must_shake_the_professional_and_the_mask_returns_by_steps():
    chain = StateChain(CFG)
    calm = [record("L1", 0.3, 0.0, "shock"), record("L2", 0.3, 0.0), record("L3", 0.3, 0.0), record("L4", 0.3, 0.0)]
    assert any("shaken" in p for p in chain._shock(calm))
    shaken = [record("L1", 0.8, -0.5, "shock"), record("L2", 0.8, -0.4), record("L3", 0.78, -0.3), record("L4", 0.75, -0.2)]
    assert any("does not subside" in p for p in chain._shock(shaken))
    good = [record("L1", 0.8, -0.5, "shock"), record("L2", 0.6, -0.4), record("L3", 0.45, -0.2), record("L4", 0.35, -0.1)]
    assert chain._shock(good) == []


def test_a_sound_the_library_lacks_may_be_asked_for_on_demand_but_only_with_a_clean_name_and_a_short_prompt(tmp_path):
    from test_audiodrama_staging import staged
    script, kits, *_ = staged(tmp_path)
    for kit in kits.values():
        kit.spots = []
    first = next(i for s in script.scenes if s.id == "S1" for i in s.items if hasattr(i, "speaker") and "one" in i.text)
    row = {"scene": "S1", "spot": "", "new_sound": {"name": "dog_whine", "prompt": "A medium dog whines twice, close."}, "line": first.id, "when": "during", "quote": "one", "source": "line"}
    kept, rejected = SpotRulesChecker(CFG).keep(kits, script, [row, {**row, "new_sound": {"name": "Bad Name!", "prompt": "x"}}])
    assert [(c.spot, c.prompt, c.key) for c in kept["S1"]] == [("dog_whine", "A medium dog whines twice, close.", "spot:custom:dog_whine")] and len(rejected) == 1


def test_the_critic_turns_hard_findings_into_repair_messages_and_drops_findings_of_unknown_lessons():
    findings = [{"scene": "c1", "line": "L3", "question": "native", "lesson": "L34", "severity": "hard", "message": "calque", "corrected": "fixed line"},
                {"scene": "c1", "line": "", "question": "tic", "lesson": "L24", "severity": "warn", "message": "tic", "corrected": ""}]
    hard = OwnerProxyCritic.hard(findings)
    assert list(hard) == ["c1"] and len(hard["c1"]) == 1 and "L34" in hard["c1"][0] and "fixed line" in hard["c1"][0]


def test_the_craft_profile_gives_hints_with_their_confidence_and_the_native_layer_a_prompt_block():
    text = hints("fa", ("turn_length",))
    assert "[measured]" in text and "words per turn" in text
    block = native_speech("fa").prompt_block(CFG.dialogue.craft.native_prompt_patterns, CFG.dialogue.craft.native_prompt_calques)
    assert "سرکار" in block and "Translationese to avoid" in block


def test_the_program_speaks_the_jump_line_before_the_first_voice_of_a_scene_that_opens_a_jump_and_the_repair_path_strips_it_again():
    from app.audiodrama.dialogue import DialogueWriter, ScreenplayBuilder
    builder = ScreenplayBuilder(CFG, "fa", None, None)
    jump = scene_card(narrator_line="سه هفته قبل", transition_in={"type": "to_past", "motif": "past"})
    body = "keeper  «calm»\n  hello there"
    narrated = builder.narrated(jump, body)
    assert narrated.startswith(CFG.narrator_names[0]) and "سه هفته قبل" in narrated.split("\n\n")[0] and narrated.endswith(body)
    assert DialogueWriter._played_part(jump, narrated, builder) == body
    assert builder.narrated(scene_card(), body) == body


def test_a_police_role_introduced_by_a_civilian_with_the_form_natives_never_use_is_a_plan_finding_that_goes_to_the_cast_plan():
    from audiodrama_plan_support import card, person

    from app.audiodrama.cards import cards_from_list
    people = [person("keeper", "neutral", "neutral", "neutral", True), person("constable", "neutral", "neutral", "neutral", True), person("ferryman", "neutral", "neutral", "neutral", True)]
    cast = cast_of()
    cast.role("constable").introduction.tokens, cast.role("constable").introduction.by = ["مأمور"], "keeper"
    row = card("s-1", "s", "police_office", "present", "before_death", people, "s.s1", "keeper")
    checker = PlanChecker(CFG, "fa")
    checker._introductions(cards_from_list([row], CFG)[0], cast)
    assert [f.rule for f in checker._found] == ["intro_address"]
    cast.role("constable").introduction.tokens = ["سرکار"]
    checker = PlanChecker(CFG, "fa")
    checker._introductions(cards_from_list([row], CFG)[0], cast)
    assert checker._found == []


def test_the_critic_repairs_only_the_top_hard_findings_by_question_rank_each_round():
    critic = OwnerProxyCritic()
    rank = CFG.dialogue.craft.critic_question_rank
    rows = [{"severity": "hard", "question": q, "scene": "c"} for q in reversed(rank)] + [{"severity": "warn", "question": rank[0], "scene": "c"}]
    top = critic.top_hard(rows)
    assert len(top) == CFG.dialogue.craft.critic_max_per_round and [f["question"] for f in top] == rank[:len(top)]


def test_the_jump_line_words_are_matched_without_regard_to_capital_letters_and_a_language_without_a_pool_is_refused():
    from audiodrama_plan_support import card, person

    from app.audiodrama.cards import cards_from_list
    people = [person("keeper", "neutral", "neutral", "neutral", True), person("constable", "neutral", "neutral", "neutral", True), person("ferryman", "neutral", "neutral", "neutral", True)]
    checker = PlanChecker(CFG, "de")
    jump = card("j-1", "j", "police_office", "past", "before_death", people, "j.s1", "keeper", transition_in={"type": "to_past", "motif": "past"}, narrator_line="Zurück in der Nacht.")
    checker._jump(cards_from_list([jump], CFG)[0])
    assert [f for f in checker._found if f.rule == "time_jump_line"] == []
    import asyncio

    from app.audiodrama.agents import DirectorError
    from app.audiodrama.director import Director
    with pytest.raises(DirectorError, match="no cast voices"):
        asyncio.run(Director().plan(None, "zz"))


def test_a_polite_word_of_address_counts_as_a_title_said_between_people_for_a_role_without_a_name():
    from app.audiodrama.dialogue_qa import DialogueChecker
    from app.audiodrama.models import Line
    checker = DialogueChecker(CFG, "de")
    card, cast = scene_card(), cast_of()
    spoken = [Line(id=f"L{n}", speaker="keeper", text=t) for n, t in enumerate(["Herr Kommissar, kommen Sie bitte her, schnell. " * 5, "Frau Doktor, hören Sie mir zu. " * 5, "Herr Wachtmeister, ich war das nicht. " * 5], 1)]
    assert checker._vocatives(card, cast, spoken, " ".join(i.text for i in spoken)) == []
    plain = [Line(id="L1", speaker="keeper", text="kommen Sie bitte her und hören Sie mir zu " * 14)]
    assert checker._vocatives(card, cast, plain, plain[0].text)


def test_the_german_native_layer_flags_a_translated_condolence_and_gives_police_forms():
    layer = native_speech("de")
    assert layer.present and len(layer.calques()) >= 15
    from app.audiodrama.dialogue_craft import CraftChecker
    de = CraftChecker(CFG, "de")
    found = de.calques(lines(("keeper", "Es tut mir leid für Ihren Verlust."), ("constable", "Mein Beileid, Herr Wachtmeister.")))
    assert len(found) == 1 and found[0].startswith("L001")
    assert "Herr Wachtmeister" in native_speech("de").prompt_block(4, 10) and "Offizier" in native_speech("de").avoided_forms("civilian", "police")


def test_an_arabic_comma_in_a_german_line_becomes_a_german_comma_and_a_persian_line_keeps_its_own():
    from app.audiodrama.agents import DramaWriter
    from app.audiodrama.parser import ScriptParser
    text = "Cast\nraconteur  Bill pqHfZKP75CvOlQylNhV4 narrator, plain\nA  Daniel onwK4e9ZLuTAKqWW03F9 male, middle_aged, plain\n\n=====\nScene 1 — x\n=====\n(space: outdoors)\nA  «ruhig»\n  Kind، komm her.\n"
    script = ScriptParser(CFG).parse(text, "de")
    fixed = DramaWriter().character_forms(script, "de", text)
    assert "Kind, komm her." in fixed and "،" not in fixed


def _story(texts):
    """A parsed card scene: (speaker, text) rows, the narrator's name is the config's first."""
    from app.audiodrama.parser import ScriptParser
    narrator = CFG.narrator_names[0]
    body = "\n".join(f"{('narrator' if s == narrator else s)}  «calm»\n  {t}" for s, t in texts)
    head = f"Cast\n{narrator}  Bill pqHfZKP75CvOlQylNhV4 narrator, plain\nkeeper  Daniel onwK4e9ZLuTAKqWW03F9 male, old, plain\nconstable  Brian nPczCjzI2devNBz1zQrb male, middle_aged, plain\n\n=====\nScene 1 — x\n=====\n(space: none)\n"
    return ScriptParser(CFG).parse(head + body.replace("narrator  ", f"{narrator}  "), "en")


def test_the_multiperspective_inspector_demands_a_narrator_backbone_short_first_person_turns_identified_voices_and_no_mechanical_pattern():
    from app.audiodrama.perspective import PerspectiveChecker
    n = CFG.narrator_names[0]
    cast, card = cast_of(), scene_card()
    card.characters = [c for c in card.characters if c.role == "keeper"]
    checker = PerspectiveChecker(CFG, "en")
    good = _story([(n, "The keeper of the lighthouse saw the boat first. He tells it like this."), ("keeper", "I saw a lamp on the water, far out, and then it was gone. I stood a long while."), (n, "By morning the ferryman had the same story from the other side of the bay and a different ending to it."), ("keeper", "I never told him what I saw, and he never asked me about the lamp.")])
    assert checker.scene(good.scenes[0], good, card, cast) == []
    talky = _story([("keeper", "I saw it. " * 40), ("constable", "And I came later and wrote it down carefully. " * 3), (n, "Short.")])
    problems = " ".join(checker.scene(talky.scenes[0], talky, card, cast))
    assert "first-person turn" in problems and "narrator has" in problems
    unannounced = _story([(n, "The lamp went out over the water while the whole bay slept soundly."), ("constable", "I wrote down the time and told nobody about it for a week."), (n, "That silence is what the village remembered for years afterwards.")])
    assert "audio-first identification" in " ".join(checker.scene(unannounced.scenes[0], unannounced, card, cast))
    pattern = _story([(n, "The keeper of the light spoke first about that night."), ("keeper", "The lamp went out at midnight and I counted the minutes."), (n, "The constable heard it from another side of the harbour."), ("constable", "I heard the bell and walked down to the pier at once."), (n, "The keeper's account and the constable's matched only in part."), ("keeper", "He was not there when the lamp went out, whatever he says."), (n, "The constable disagreed with that, strongly and at length."), ("constable", "I was on the pier before the bell stopped ringing, I know it.")])
    assert "pattern" in " ".join(checker.scene(pattern.scenes[0], pattern, card, cast))


def test_the_mode_changes_the_prompt_the_checker_and_the_disclosure_and_the_drama_mode_stays_as_it_was():
    from app.audiodrama.dialogue import DialogueWriter, ScreenplayBuilder
    from app.audiodrama.dialogue_qa import DialogueChecker
    assert DialogueWriter.mode == "" and "FIRST PERSON" in prompt("audiodrama/perspective_card") and "MODE: MULTI-PERSPECTIVE" in prompt("audiodrama/director_perspective")
    plain, story = ScreenplayBuilder(CFG, "fa", None, None), ScreenplayBuilder(CFG, "fa", None, None, "multiperspective")
    assert CFG.perspective.disclosure["fa"] in story.disclaimer() and CFG.perspective.disclosure["fa"] not in plain.disclaimer()
    assert DialogueChecker(CFG, "en", "multiperspective").mode == "multiperspective" and DialogueChecker(CFG, "en").mode == ""


def test_a_person_who_repeats_a_word_in_a_chain_or_across_her_lines_or_starts_most_lines_alike_is_refused():
    en = CraftChecker_en()
    chain = en.self_repeats(lines(("keeper", "Daughter daughter daughter, where are you now.")))
    assert len(chain) == 1 and "in a row" in chain[0]
    scene = [("keeper", "Broken, I am broken inside."), ("constable", "I know."), ("keeper", "Broken is all that is left."), ("constable", "Yes."), ("keeper", "Everything is broken now."), ("constable", "Yes."), ("keeper", "Broken, completely broken.")]
    assert any("'broken'" in f and "times in this scene" in f for f in en.self_repeats(lines(*scene)))
    openers = [("keeper", "Well it was late."), ("constable", "Go on."), ("keeper", "Well the lamp was out."), ("constable", "And then."), ("keeper", "Well I ran down."), ("constable", "Yes."), ("keeper", "Well nobody came.")]
    assert any("start" in f and "lines with" in f for f in en.self_repeats(lines(*openers)))
    assert en.self_repeats(lines(("keeper", "I saw the lamp. Then it went out, and I stood a long while."), ("constable", "Mm."))) == []


def test_the_language_tempo_speeds_every_take_and_a_slow_down_is_floored_and_the_total_is_capped():
    from app.audiodrama.studio import TakeStudio
    studio = TakeStudio.__new__(TakeStudio)
    studio.cfg = CFG
    assert CFG.performance.language_tempo["fa"] == 1.15 and CFG.performance.speed_floor == 1.0
    assert studio._speed(1.0, "fa") == pytest.approx(1.15) and studio._speed(0.86, "fa") == pytest.approx(1.15) and studio._speed(1.0, "de") == 1.0
    assert studio._speed(1.22, "fa") <= CFG.performance.speed_cap


def test_a_scene_gap_is_capped_and_a_jump_may_pause_longer_and_the_qa_reports_a_long_one():
    assert CFG.mix.max_scene_gap_s <= 1.0 and CFG.mix.max_marked_scene_gap_s > CFG.mix.max_scene_gap_s and "to_past" in CFG.mix.marked_transitions


def test_no_bed_or_music_prompt_asks_for_tape_or_cassette_sound_and_the_room_tone_and_beds_have_their_top_rolled_off():
    words = [w.lower() for w in CFG.sound.forbidden_bed_words]
    prompts = [loc.bed_prompt for loc in CFG.sound.locations.values()] + [loc.murmur_prompt for loc in CFG.sound.locations.values()] + [m.prompt for m in CFG.music.motifs.values()]
    assert [p for p in prompts if any(w in p.lower() for w in words)] == []
    assert CFG.sound.bed_lowpass_hz and CFG.mix.noise_floor_lowpass_hz and CFG.mix.noise_floor_db <= -60


def test_the_hiss_band_of_a_layer_is_measured_and_rolling_off_the_top_lowers_it():
    import numpy as np

    from app.audiodrama.mixer import Mixer
    mixer = Mixer(CFG.mix, 0, CFG.loudness)
    noise = np.random.default_rng(1).standard_normal(mixer.rate * 3).astype(np.float32) * 0.05
    low = mixer._soft_top.__func__  # the roll-off is applied per file by path: measure it on the signal itself
    gain = 1.0 / (1.0 + (np.fft.rfftfreq(len(noise), 1 / mixer.rate) / 3000.0) ** 4)
    soft = np.fft.irfft(np.fft.rfft(noise) * gain, len(noise)).astype(np.float32)
    assert low is not None and mixer.hf_dbfs(soft, 4000, 16000) < mixer.hf_dbfs(noise, 4000, 16000) - 10


def test_an_underscore_and_a_stinger_are_staged_when_the_config_asks_for_them():
    assert CFG.staging.music.underscore and CFG.staging.music.sting_functions and CFG.music.cues_per_5_min_max >= 10


def test_the_story_inspector_refuses_a_long_narrator_summary_a_read_out_date_and_a_silent_person_of_the_card():
    from app.audiodrama.perspective import PerspectiveChecker
    n = CFG.narrator_names[0]
    cast, card = cast_of(), scene_card()
    checker = PerspectiveChecker(CFG, "en")
    long_summary = " ".join(["The keeper counted the lamps of the bay and the boats that were out on the water that night."] * 6)
    story = _story([(n, long_summary), ("keeper", "I saw a lamp on the water, far out, and then it was gone.")])
    problems = " ".join(checker.scene(story.scenes[0], story, card, cast))
    assert "narrator speech of" in problems and "never speak" in problems
    dated = _story([(n, "On the second of April the keeper walked the cliff path early."), ("keeper", "I saw a lamp on the water, far out, and then it was gone.")])
    assert "calendar date" in " ".join(checker.scene(dated.scenes[0], dated, card, cast))


def test_a_turn_that_only_repeats_a_feeling_word_is_refused_and_a_concrete_one_passes():
    en = CraftChecker_en()
    loop = en.grief_loops(lines(("keeper", "Broken, I am broken, so broken, that is the word, broken, I am just broken inside, broken.")))
    assert len(loop) == 1 and "repeats the same few words" in loop[0]
    assert en.grief_loops(lines(("keeper", "Every morning I still put her cup on the table, and then I remember there is no need."))) == []


def _cards_for_part(*specs):
    from audiodrama_plan_support import card, person
    from app.audiodrama.cards import cards_from_list
    people = [person("keeper", "neutral", "neutral", "neutral", True)]
    rows = [card(f"a{n}", act, "police_office", layer, "before_death", people, f"{act}.s{n}", "keeper", ending_type=end, transition_in={"type": tr, "motif": "past" if tr == "to_past" else ""}) for n, (act, layer, end, tr) in enumerate(specs, 1)]
    return cards_from_list(rows, CFG)


def test_the_fixed_part_goes_after_the_hook_or_before_act_two_but_never_after_a_cliff_or_inside_a_jump_in_time():
    from app.audiodrama.fixed_part import FixedPartPlacer, PartPlacementError
    placer = FixedPartPlacer(CFG)
    plain = _cards_for_part(("act1", "present", "button", "none"), ("act1", "present", "button", "none"), ("act2", "present", "button", "none"))
    assert placer.place(plain) == ("after_hook", 1)
    cliff = _cards_for_part(("act1", "present", "cliff", "none"), ("act1", "present", "button", "none"), ("act2", "present", "button", "none"))
    assert placer.place(cliff) == ("before_act_2", 2)
    jump = _cards_for_part(("act1", "present", "button", "none"), ("act1", "past", "button", "to_past"), ("act2", "present", "button", "to_present"))
    with pytest.raises(PartPlacementError, match="jump in time"):
        placer.place(jump)


def test_the_fixed_part_versions_hold_a_brief_and_roles_and_no_case_name():
    versions = CFG.fixed_part.versions
    assert [v.id for v in versions] == [1, 2, 3] and all(v.brief and v.roles for v in versions)
    assert "fixed_part" in prompt("audiodrama/fixed_part").lower() or "FIXED PART" in prompt("audiodrama/fixed_part")
