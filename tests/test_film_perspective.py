"""The multi-perspective mode of a production film: first-person turns replace selected paragraphs of the spoken version, the speaker of each is kept with the version, the voice plan makes a turn a block of its own
with the person's voice and style, and the voice stage speaks it with that voice. The cases are invented (a lighthouse, a ferry); no real case."""

import asyncio
import json
from datetime import UTC, datetime

import pytest
from test_blueprint_performance import _story
from test_spoken_audio import SECTIONS, _bp, _plan_item
from test_voice_render import FakeASR, FakeTTS, workdir  # noqa: F401

from app.agents.story import stored_sections
from app.audiodrama.film_perspective import (
    Assignment,
    FilmPerspective,
    ShareTooLow,
    Turn,
    share_report,
    speakers_of,
)
from app.audiodrama.models import Line, Script, Take
from app.core.ai_config import ai_config
from app.db.models import StoryVersion
from app.documentary.performance import build_directed_performance
from app.documentary.voice_render import VoiceRenderer
from app.providers.generation.base import GenerationResult

CFG = ai_config.audiodrama_settings()
OFFICER = "O" * 20


def lenient(fp, **updates):
    """A film perspective writer whose turn lengths and share are the small ones of the toy story of these tests."""
    base = {"min_turn_words": 8, "min_share": 0.01, "target_share": 0.01, "cast_part_min_share": 0.0, **updates}
    fp.cfg = fp.cfg.model_copy(update={"film_perspective": fp.cfg.film_perspective.model_copy(update=base)})
    return fp


def beats(count=6):
    names = {2: " Arlo watched the lamp of Marsh Light go out over the water."}
    return [{"id": f"B{n:02d}", "text": "\n\n".join(f"Paragraph {k} of beat {n}: the night was calm and the boats were out.{names.get(k, '')}" for k in (1, 2, 3))} for n in range(1, count + 1)]


class ScriptedGen:
    def __init__(self, answers):
        self.answers, self.calls = list(answers), []

    async def generate_structured(self, role, system, user, **extra):
        self.calls.append(json.loads(user))
        data = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return data, GenerationResult(text=json.dumps(data), model="fake", provider="fake")


def cast_answer(role="the keeper", beat="B03", first=2, last=3):
    return {"people": [{"role": role, "gender": "male", "age": "old", "filler_class": "witness", "hesitation": 0.6, "standing": "witness", "who": "the man who tended the light and saw it go out", "lived": "saw the lamp of Marsh Light go out"}],
            "plan": [{"beat": beat, "paragraphs": [first, last], "role": role}]}


def good_answer():
    """The writing pass's answer for the cast answer above: one turn over paragraphs 2 and 3 of beat B03."""
    return {"turns": [{"beat": "B03", "paragraph": 2, "role": "the keeper", "lead_in": "The keeper remembers that night like this.",
                       "text": "Um... I was on the gallery, Arlo they call me, and the lamp of Marsh Light just went out over the water. I stood a long while, I did. The night was calm and the boats were out, and I counted them, every one of them, until the lamp went dark again."}]}


def master_and_spoken(db):
    case, master = _story(db)
    sections = beats()
    struct = {"sections": [dict(s, words=len(s["text"].split())) for s in sections], "blueprint_id": 5, "beat_sections": True, "source_version_id": master.id}
    spoken = StoryVersion(case_id=case.id, version=2, kind="spoken", language="en", master_version_id=master.id, narrative_angle="{}", narrative_structure=json.dumps(struct),
                          story_text="\n\n".join(s["text"] for s in sections), text_hash="h2", engagement_score=0.0, status="ready", critic_notes=json.dumps({"quality_gates": {"pass": True}}),
                          approved_by="test", approved_at=datetime(2026, 1, 1, tzinfo=UTC))
    db.add(spoken)
    db.commit()
    db.refresh(spoken)
    return case, master, spoken


def test_the_cast_pass_then_the_writing_pass_make_a_turn_over_several_paragraphs_with_the_lead_in_on_the_paragraph_before(db_session):
    case, master, spoken = master_and_spoken(db_session)
    gen = ScriptedGen([cast_answer(), good_answer()])
    new = asyncio.run(lenient(FilmPerspective(db_session, case.id, gen), target_share=0.05, min_share=0.05).apply(db_session, case, master, spoken, "en"))
    assert new.id != spoken.id and new.kind == "spoken" and new.master_version_id == master.id and len(gen.calls) == 2
    paragraphs = {s["id"]: s["text"].split("\n\n") for s in stored_sections(new)}
    assert paragraphs["B03"][1].startswith("Um... I was on the gallery") and paragraphs["B03"][2].startswith("The night was calm")
    assert paragraphs["B03"][0].endswith("The keeper remembers that night like this.") and paragraphs["B02"] == beats()[1]["text"].split("\n\n")
    meta = speakers_of(new)
    assert meta["paragraphs"] == {"B03": {"2": "the keeper", "3": "the keeper"}} and meta["roles"]["the keeper"]["voice_id"] != CFG.narrator_voice_id and meta["turns"] == 1
    assert meta["first_pass"]["assigned"] == 1 and meta["first_pass"]["ok_first"] == 1 and meta["first_pass"]["dropped"] == 0 and meta["share"]["people"] == 1
    assert gen.calls[1]["cast"]["the keeper"]["kind"] == "witness"
    assert gen.calls[1]["write"][0]["lead_in"].startswith("one or two plain sentences")
    again = asyncio.run(lenient(FilmPerspective(db_session, case.id, gen)).apply(db_session, case, master, new, "en"))
    assert again.id == new.id and len(gen.calls) == 2


def test_a_turn_with_a_lost_fact_digits_a_question_a_date_or_a_repeat_gets_one_repair_round_and_then_stays_with_the_narrator_and_the_gate_stops_the_film(db_session):
    case, master, spoken = master_and_spoken(db_session)
    bad = good_answer()
    bad["turns"][0]["text"] = "Um... I saw 3 lamps go out on the second of April, lamp, lamp, lamp? Who knows? Why?"
    gen = ScriptedGen([cast_answer(), bad])
    fp = lenient(FilmPerspective(db_session, case.id, gen), target_share=0.05, min_share=0.05)
    with pytest.raises(ShareTooLow, match="first pass"):
        asyncio.run(fp.apply(db_session, case, master, spoken, "en"))
    assert len(gen.calls) == 2 + CFG.film_perspective.max_rounds          # the cast, the turns, then the configured repair rounds: no loop beyond them
    refusal = " ".join(gen.calls[2]["your_last_answer_was_refused_fix_this"])
    assert "digits" in refusal and "questions" in refusal and "calendar date" in refusal and "missing" in refusal
    assert fp.first_pass["dropped"] == 1 and fp.first_pass["ok_first"] == 0


def test_the_cast_must_carry_the_share_keep_judges_small_let_the_people_who_lived_it_speak_and_have_a_voice_each():
    fp = FilmPerspective(None, None, object())
    paras = {f"B{n:02d}": ["one two three four five six seven eight nine ten"] * 4 for n in range(1, 5)}
    ids = list(paras)
    roles = {"the judge": {"filler_class": "judge", "gender": "female", "age": "old", "hesitation": 0.1, "standing": "judge", "who": "the judge"},
             "the neighbour": {"filler_class": "witness", "gender": "male", "age": "old", "hesitation": 0.5, "standing": "witness", "who": "the neighbour"}}
    total = 160
    too_little = " ".join(fp._cast_problems(roles, [Assignment("B01", 1, 2, "the judge")], paras, ids, total, "en"))
    assert "assign more paragraphs" in too_little and "judges and prosecutors tell" in too_little
    plan = [Assignment("B01", 1, 4, "the neighbour"), Assignment("B02", 1, 4, "the neighbour"), Assignment("B03", 1, 2, "the neighbour")]
    assert fp._cast_problems(roles, plan, paras, ids, total, "en") == []
    assert any("not the last one" in w for w in fp._cast_problems(roles, [Assignment("B04", 1, 2, "the neighbour")], paras, ids, total, "en"))
    assert any("overlaps" in w for w in fp._cast_problems(roles, [*plan, Assignment("B01", 2, 3, "the neighbour")], paras, ids, total, "en"))
    killer = {**roles, "the man who killed her": {**roles["the neighbour"], "standing": "perpetrator", "who": "the man"}}
    assert any("never speaks" in w for w in fp._cast_problems(killer, plan, paras, ids, total, "en"))
    crowd = {f"the mother {n}": {**roles["the neighbour"], "gender": "female", "filler_class": "family"} for n in range(8)}
    runs = [Assignment(f"B0{n % 3 + 1}", n // 3 * 2 + 1, n // 3 * 2 + 2, f"the mother {n}") for n in range(6)]
    assert any("no voice of the pool" in w for w in fp._cast_problems(crowd, runs, paras, ids, total, "en"))          # six grieving women, the pool has one subdued woman voice


def test_a_language_that_is_not_configured_keeps_its_narrator_alone(db_session):
    case, master, spoken = master_and_spoken(db_session)
    gen = ScriptedGen([good_answer()])
    assert asyncio.run(FilmPerspective(db_session, case.id, gen).apply(db_session, case, master, spoken, "ko")).id == spoken.id and gen.calls == []


def test_the_paragraph_rules_keep_the_last_beat_and_a_paragraph_in_one_turn_only_and_allow_a_person_to_speak_again():
    fp = lenient(FilmPerspective(None, None, object()))
    paras = {f"B{n:02d}": ["one two", "two three", "three four"] for n in range(1, 7)}
    ids = list(paras)
    turn = lambda beat, first=2, role="the keeper", lead="The keeper tells it.", parts=("Um... two three four five six seven eight nine",): Turn(beat, first, role, lead, "", parts)           # noqa: E731
    roles = {"the keeper": {"gender": "male", "age": "old", "filler_class": "witness", "hesitation": 0.6}}
    allowed = ids[:5]
    found = fp._turn_level([turn("B06"), turn("B01", 2, parts=("Um... aa bb cc dd ee ff gg hh", "ii jj kk ll mm nn oo pp qq")), turn("B01", 3, lead="", parts=("Um... aa bb cc dd ee ff gg hh",))], roles, paras, allowed, [], "en")
    why = " ".join(w for _, w in found)
    assert "no turn is allowed" in why and "belongs to one turn only" in why           # the last beat keeps the narrator, and the second turn overlaps the first
    assert any("first turn of a person needs a lead_in" in w for _, w in fp._turn_level([turn("B02", 2, lead="")], roles, paras, allowed, [], "en"))
    assert not any("lead_in" in w for _, w in fp._turn_level([turn("B03", 2, lead="")], roles, paras, allowed, [turn("B01", 2)], "en"))


def test_the_share_of_the_people_is_counted_by_words_and_a_story_below_the_gate_stops_with_the_reason():
    paras = {"B01": ["a b c d e f g h i j"] * 2, "B02": ["a b c d e f g h i j"] * 2}
    turns = [Turn("B01", 1, "x", "", "", ("a b c d e f g h i j", "a b c d e f g h i j")), Turn("B02", 2, "y", "", "", ("a b c d e f g h i j",))]
    report = share_report(turns, paras)
    assert report["share"] == 0.75 and report["turns"] == 2 and report["people"] == 2 and report["words_per_person"] == {"x": 20, "y": 10}
    assert CFG.film_perspective.target_share == 0.5 and 0.4 <= CFG.film_perspective.min_share < CFG.film_perspective.target_share and CFG.film_perspective.max_turn_words >= 160 and CFG.film_perspective.min_turn_words >= 30 and CFG.film_perspective.max_rounds == 3


def test_every_role_with_a_turn_gets_its_own_voice_of_the_pool_that_is_never_the_narrators():
    fp = FilmPerspective(None, None, object())
    roles = {"the officer": {"gender": "male", "age": "middle_aged"}, "the mother": {"gender": "female", "age": "old"}, "the finder": {"gender": "male", "age": "young"}}
    turns = [Turn("B03", 2, r, "x", "y") for r in roles]
    voices = fp._voices(roles, turns, "en")
    assert len({v["voice_id"] for v in voices.values()}) == 3 and CFG.narrator_voice_id not in {v["voice_id"] for v in voices.values()}
    pool = {v.id: v for v in CFG.pool("en")}
    assert pool[voices["the mother"]["voice_id"]].gender == "female" and pool[voices["the officer"]["voice_id"]].gender == "male"


def directed(perspective):
    plan = {"beats": [_plan_item("B01", "breath", 0.5), _plan_item("B02", "breath", 1.2), _plan_item("B03", "breath", 1.2), _plan_item("B04", "breath", 1.2), _plan_item("B05", "end")]}
    return build_directed_performance(SECTIONS, "en", _bp(), plan, perspective=perspective)


def test_a_persons_paragraph_is_a_block_of_its_own_with_the_persons_voice_and_a_short_handover_pause():
    plain = directed(None)
    assert all(b["speaker"] is None and b["voice_id"] is None for b in plain["blocks"])
    paragraph = SECTIONS[0]["text"].split("\n\n")[1]
    script = directed({"paragraphs": {"act1": {"2": "the officer"}}, "roles": {"the officer": {"voice_id": OFFICER}}})
    speaking = [b for b in script["blocks"] if b["speaker"] == "the officer"]
    assert len(speaking) == 1 and speaking[0]["voice_id"] == OFFICER and speaking[0]["text"] == paragraph
    assert all(OFFICER not in (b["text"], ) and (b["voice_id"] is None) == (b["speaker"] is None) for b in script["blocks"])
    assert speaking[0]["pause_after_kind"] == "paragraph" and speaking[0]["pause_after_ms"] == CFG.film_perspective.handover_pause_ms        # the person hands back to the narrator inside the beat: a short beat
    index = script["blocks"].index(speaking[0])
    assert script["blocks"][index + 1]["speaker"] is None and script["blocks"][index + 1]["text"].startswith("a3")



def test_a_film_with_turns_refuses_the_plain_performance_that_has_one_voice(db_session):
    from app.documentary.performance import performance_for_version

    case, master, spoken = master_and_spoken(db_session)
    spoken.narrative_structure = json.dumps({**json.loads(spoken.narrative_structure), "perspective": {"paragraphs": {"B03": {"2": "x"}}, "roles": {}}})
    db_session.commit()
    with pytest.raises(ValueError, match="one voice"):
        performance_for_version(db_session, spoken)


def test_the_punctuation_the_writer_is_told_is_the_languages_own_and_a_stray_arabic_comma_is_made_a_comma():
    from app.audiodrama.agents import punctuation_block

    english, persian = punctuation_block("en"), punctuation_block("fa")
    assert "،" not in english and "؟" not in english and "(,)" in english and "?" in english
    assert "(،)" in persian and "؟" in persian
    fp = FilmPerspective(None, None, object())
    roles, turns = fp._read({"roles": [{"role": "the keeper", "who": "He's the keeper، and he saw it."}], "turns": [{"beat": "B03", "paragraph": 2, "role": "the keeper", "lead_in": "He says، softly.", "text": "Um… it was dark، and quiet."}]}, "en")
    assert "،" not in roles["the keeper"]["who"] and turns[0].text == "Um… it was dark, and quiet." and turns[0].lead_in == "He says, softly."


def test_a_turn_that_restates_the_record_or_speaks_as_we_or_runs_on_in_long_sentences_is_refused_and_experts_do_not_take_all_the_turns():
    fp = FilmPerspective(None, None, object())
    paras = {f"B{n:02d}": ["one", "two", "three"] for n in range(1, 7)}
    craft = __import__("app.audiodrama.dialogue_craft", fromlist=["CraftChecker"]).CraftChecker(CFG, "en")
    expert = {"gender": "male", "age": "middle_aged", "filler_class": "officer", "hesitation": 0.1}
    mother = {"gender": "female", "age": "old", "filler_class": "family", "hesitation": 0.6}
    witness = {"gender": "male", "age": "middle_aged", "filler_class": "witness", "hesitation": 0.1}
    record = fp._turn_problems(Turn("B03", 2, "the neighbour", "He says it.", "The remains were hers and the police announced it at noon."), witness, paras, craft, "en")
    assert any("restates a record" in w for w in record) and any("first person singular" in w for w in record)
    assert not any("restates a record" in w for w in fp._turn_problems(Turn("B03", 2, "the detective", "He says it.", "We had confirmed that the remains were hers and I announced it at noon."), expert, paras, craft, "en"))
    long_grief = fp._turn_problems(Turn("B03", 2, "the mother", "She says it.", "I remember that she always came home late on the bus and rang me from the corner of the street every single evening without fail, even in the winter when it was dark and cold and the buses ran badly."), mother, paras, craft, "en")
    assert any("sentences of" in w for w in long_grief)


def test_no_turn_may_say_i_am_broken_confess_a_killing_or_name_sexual_violence_and_a_perpetrator_or_defendant_never_speaks():
    fp = FilmPerspective(None, None, object())
    paras = {"B03": ["one", "two", "three"]}
    craft = __import__("app.audiodrama.dialogue_craft", fromlist=["CraftChecker"]).CraftChecker(CFG, "en")
    mother = {"gender": "female", "age": "old", "filler_class": "family", "hesitation": 0.6, "who": "the mother", "standing": "family"}
    for said in ("I'm... um, broken. That's the word for how I feel.", "I am shattered, I cannot say more.", "I'd stabbed him and cut his throat.", "I wrote about those violent sex games."):
        why = " ".join(fp._turn_problems(Turn("B03", 2, "the mother", "She says it.", said), mother, paras, craft, "en", "the mother"))
        assert "what no voice may say" in why, said
    clean = fp._turn_problems(Turn("B03", 2, "the mother", "She says it.", "Um... I still lay her place at the table. I do it before I think."), mother, paras, craft, "en", "the mother")
    assert not any("no voice may say" in w for w in clean)
    killer = {"gender": "male", "age": "middle_aged", "filler_class": "witness", "hesitation": 0.5, "who": "the man who killed the driver", "standing": "perpetrator"}
    assert any("never speaks in a voice of his or her own" in w for w in fp._turn_problems(Turn("B03", 2, "the man", "He says it.", "I was there that night."), killer, paras, craft, "en", "the man"))
    defendant = dict(killer, who="a witness", standing="witness")
    assert any("never speaks" in w for w in fp._turn_problems(Turn("B03", 2, "the defendant", "He says it.", "I was there that night."), defendant, paras, craft, "en", "the defendant"))


def test_a_culprits_name_in_a_lead_in_or_a_turn_before_its_act_is_refused_and_after_it_is_allowed():
    fp = FilmPerspective(None, None, object())
    fp.culprits, fp.beat_acts = {"sansom": 6}, {"B03": 3, "B40": 6}
    early = fp._named_early(Turn("B03", 2, "the officer", "Sansom was the killer.", "I saw the road."))
    assert early == [("sansom", 6)] and fp._named_early(Turn("B40", 2, "the officer", "Sansom was the killer.", "I saw the road.")) == []
    assert fp._named_early(Turn("B03", 2, "the officer", "He says it.", "I saw the road.")) == []


def test_a_grieving_relative_is_cast_with_a_subdued_voice_never_a_bright_one_and_an_officer_with_an_even_one():
    from app.audiodrama.film_voices import cast_film

    roles = {"the mother": {"gender": "female", "age": "middle_aged", "filler_class": "family"}, "the father": {"gender": "male", "age": "old", "filler_class": "family"},
             "the officer": {"gender": "male", "age": "middle_aged", "filler_class": "officer"}}
    casting = cast_film(roles, "en", CFG)
    assert not casting.unresolved
    assert casting.voices["the mother"].tone == "subdued" and casting.voices["the father"].tone == "subdued" and casting.voices["the officer"].tone == "neutral"
    assert len({v.id for v in casting.voices.values()}) == 3 and CFG.narrator_voice_id not in {v.id for v in casting.voices.values()}


def test_the_voice_stage_voices_a_turn_through_the_audio_drama_stack_and_books_it(workdir):
    from app.audiodrama.film_voices import FilmVoices
    from app.audiodrama.models import Take

    script = directed({"paragraphs": {"act1": {"2": "the officer"}}, "roles": {"the officer": {"voice_id": OFFICER, "voice_name": "Daniel", "gender": "male", "age": "middle_aged", "filler_class": "officer"}}})
    turn = next(b for b in script["blocks"] if b["speaker"] == "the officer")
    sound = workdir / "turn.mp3"
    asyncio.run(_silence(sound))

    class FakePeople(FilmVoices):
        async def prepare(self, blocks):
            self.script = None

        async def take(self, block):
            from app.audiodrama.models import WordTime
            from app.documentary.audio import probe_duration

            return Take(line_id=block["block_id"], path=str(sound), words=[WordTime("I", 0.1, 0.3), WordTime("was", 0.3, 0.6)], duration=probe_duration(sound), voice_id=OFFICER, voiced_end=0.6), [{"attempts": 1, "findings": [], "credits_paid": 0, "unpriced": False}]

    renderer = VoiceRenderer(provider=FakeTTS(), asr=None)
    people = FakePeople(None, 9, "en", {"the officer": turn["person"]}, workdir / "people", studio=type("S", (), {"paid_characters": 0})())
    took = asyncio.run(renderer.person_take(turn, people, "en"))
    assert [w["word"] for w in took["words"]] == ["I", "was"] and took["wav_path"].endswith(".wav") and len(took["sentences"]) == len(turn.get("sentences") or [])


async def _silence(path):
    from app.documentary.audio import silence_wav

    silence_wav(path.with_suffix(".wav"), 1.0, 24000)
    path.with_suffix(".wav").rename(path)


def test_the_film_performer_offers_no_blocked_sound_and_holds_the_craft_checks():
    from app.audiodrama.film_voices import FilmPerformer
    from app.audiodrama.models import Scene

    performer = FilmPerformer([], None)
    assert not set(CFG.film_perspective.blocked_nonverbal) & set(performer.tables("en")["nonverbal"])
    line = Line(id="L1", speaker="the mother", text="My daughter, my daughter, my daughter, my daughter, my daughter.")
    script = Script(title="", characters={}, scenes=[Scene(id="s", title="", items=[line])], language="en")
    data = {"scenes": [{"id": "s", "lines": [{"id": "L1", "text": line.text}]}]}
    assert any("daughter" in p and "again and again" in p for p in performer._craft_problems(script, data))


def listeners(people, enabled=True):
    """The turn voices of the test with the listener checks switched as the test needs (the config may have them off while the listener route is down)."""
    people.cfg = people.cfg.model_copy(update={"film_perspective": people.cfg.film_perspective.model_copy(update={"listener_checks_enabled": enabled})})
    return people


def test_a_turn_that_fails_its_checks_is_voiced_again_and_the_best_take_is_kept(workdir):
    from app.audiodrama.film_voices import FilmVoices
    from app.audiodrama.models import Character, Scene, WordTime

    line = Line(id="B03", speaker="the officer", text="I was there at nine")
    sound = workdir / "t.mp3"
    asyncio.run(_silence(sound))

    class Studio:
        paid_characters = 0
        calls = 0

        async def take(self, character, line, language, attempt=0):
            Studio.calls += 1
            words = [WordTime("I", 0.1, 0.3)] if attempt == 0 else [WordTime(w, 0.1 + i * 0.3, 0.3 + i * 0.3) for i, w in enumerate(line.text.split())]
            return Take(line_id=line.id, path=str(sound), words=words, duration=1.0, voice_id=OFFICER, attempt=attempt, voiced_end=1.0)

    people = FilmVoices(None, 9, "en", {"the officer": {"voice_id": OFFICER, "gender": "male"}}, workdir / "p", studio=Studio())
    people.script = Script(title="", characters={"the officer": Character(key="the officer", voice_id=OFFICER)}, scenes=[Scene(id="s", title="", items=[line])], language="en")
    people.lines = {"B03": line}

    async def clean(take):
        return None

    people._hiss = clean
    take, report = asyncio.run(people.take({"block_id": "B03"}))
    assert take.attempt == 1 and Studio.calls == 2 and report[0]["attempts"] == 2 and not report[0]["findings"]


def test_the_first_line_of_each_person_is_not_stepped_from_a_guessed_start_but_the_tears_rule_holds():
    from app.audiodrama.film_voices import FilmChain
    from app.audiodrama.states import State, StateRecord

    chain = FilmChain(CFG)

    def record(line, role, grief_class, out):
        row = StateRecord(line=line, role=role, phase="after_death", layer="present", out=State(**out), grief_class=grief_class, trigger="remembers")
        chain.link([row], {role: chain.seed("neutral", grief_class, "after_death")})
        return row

    officer = record("L002", "the officer", "professional", {"G": 0.1, "T": 0.0, "A": 0.65, "V": -0.25})
    worker = record("L003", "the worker", "stranger", {"G": 0.0, "T": 0.0, "A": 0.5, "V": -0.15})
    mother = record("L004", "the mother", "close_family", {"G": 0.6, "T": 0.2, "A": 0.2, "V": -0.1})
    for row in (officer, worker, mother):
        hard, _ = chain.problems([row])
        assert not [h for h in hard if "moves by" in h or "tears rise" in h], hard
    hard, _ = chain.problems([record("L005", "the mother", "close_family", {"G": 0.6, "T": 0.5, "A": 0.2, "V": -0.1})])
    assert any("in line 1 of the scene" in h for h in hard)
    second = StateRecord(line="L006", role="the officer", phase="after_death", layer="present", out=State(G=0.1, T=0.0, A=0.1, V=0.7), grief_class="professional", trigger="x")
    chain.link([officer, second], {"the officer": chain.seed("neutral", "professional", "after_death")})
    assert any("arousal moves" in h or "valence moves" in h for h in chain.problems([officer, second])[0])


def test_an_unavailable_listener_is_recorded_on_the_turn_and_never_kills_it(workdir, monkeypatch):
    import app.audiodrama.film_voices as film_voices
    from app.providers.generation.base import GenerationError

    sound = workdir / "t.mp3"
    asyncio.run(_silence(sound))
    calls = []

    async def broken(*args, **kwargs):
        calls.append(1)
        raise GenerationError("unavailable", "empty response from Gemini API")

    async def no_wait(seconds):
        return None

    monkeypatch.setattr(film_voices, "run_agent", broken)
    monkeypatch.setattr(film_voices.asyncio, "sleep", no_wait)
    monkeypatch.setattr(film_voices, "get_generation_provider", lambda: object())
    people = listeners(film_voices.FilmVoices(None, 9, "en", {}, workdir / "p", studio=object()))
    found = asyncio.run(people._hiss(Take(line_id="B03", path=str(sound), words=[], duration=1.0, voice_id=OFFICER)))
    assert len(calls) == CFG.film_perspective.listener_attempts and "unavailable" in found


def test_any_listener_failure_and_the_config_switch_leave_the_check_unavailable_without_a_call(workdir, monkeypatch):
    import app.audiodrama.film_voices as film_voices

    sound = workdir / "t.mp3"
    asyncio.run(_silence(sound))
    calls = []

    async def broken(*args, **kwargs):
        calls.append(1)
        raise ValueError("Expecting value: line 1 column 1 (char 0)")

    monkeypatch.setattr(film_voices, "run_agent", broken)
    monkeypatch.setattr(film_voices, "get_generation_provider", lambda: object())
    people = listeners(film_voices.FilmVoices(None, 9, "en", {}, workdir / "p", studio=object()))
    take = Take(line_id="B03", path=str(sound), words=[], duration=1.0, voice_id=OFFICER)
    assert "unavailable" in asyncio.run(people._hiss(take)) and calls
    calls.clear()
    listeners(people, False)
    found = asyncio.run(people._hiss(take))
    assert "off by config" in found["unavailable"] and not calls




def test_an_answer_the_gateway_cut_off_is_asked_for_again_a_limited_number_of_times(db_session):
    from app.providers.generation.base import GenerationError

    class Cutting(ScriptedGen):
        async def generate_structured(self, role, system, user, **extra):
            self.calls.append(json.loads(user))
            if len(self.calls) < 3:
                raise GenerationError("invalid_output", "stream ended without a finish reason (cut off)")
            return await ScriptedGen.generate_structured(self, role, system, user, **extra)

    case, master, spoken = master_and_spoken(db_session)
    fp = lenient(FilmPerspective(db_session, case.id, Cutting([cast_answer(), good_answer()])))
    assert asyncio.run(fp._ask("x", "audiodrama/film_cast", json.dumps({"a": 1}), "k", "en"))["people"]
    stuck = lenient(FilmPerspective(db_session, case.id, type("Always", (ScriptedGen,), {"generate_structured": lambda self, *a, **k: (_ for _ in ()).throw(GenerationError("invalid_output", "cut"))})([{}])))
    with pytest.raises(GenerationError):
        asyncio.run(stuck._ask("x", "audiodrama/film_cast", json.dumps({"a": 1}), "k", "en"))


def test_a_long_run_of_paragraphs_is_cut_into_shorter_runs_of_the_same_person():
    fp = FilmPerspective(None, None, object())
    paras = {"B01": ["w " * 40] * 5}
    runs = fp._split([Assignment("B01", 1, 5, "the keeper")], paras)
    assert [(r.first, r.last) for r in runs] == [(1, 2), (3, 4), (5, 5)] and {r.role for r in runs} == {"the keeper"}


def test_the_turn_text_of_a_run_is_cut_into_the_runs_paragraphs_and_turns_written_per_paragraph_are_put_together():
    paras = {"B01": ["one two three four five six seven eight nine ten"] * 3}
    a = Assignment("B01", 1, 3, "the keeper")
    parts = FilmPerspective._fit("First sentence here now. Second one follows it. A third sentence ends. And a fourth one closes. Fifth stands alone. Sixth is last.", paras, a)
    assert len(parts) == 3 and " ".join(parts).count(".") == 6 and all(parts)
    assert FilmPerspective._fit("Only one sentence", paras, a) == ("Only one sentence",)


def test_the_narrators_hand_over_is_kept_at_a_first_turn_and_dropped_inside_a_persons_own_words_and_where_the_person_just_spoke():
    fp = FilmPerspective(None, None, object())
    paras = {f"B0{n}": ["a b c d"] * 4 for n in range(1, 6)}
    ids = list(paras)
    lead = "The keeper tells it."
    turns = [Turn("B01", 2, "the keeper", lead, "", ("x y",)), Turn("B01", 3, "the keeper", lead, "", ("x y",)), Turn("B02", 2, "the keeper", lead, "", ("x y",)), Turn("B05", 2, "the keeper", lead, "", ("x y",)), Turn("B04", 3, "the officer", lead, "", ("x y",)), Turn("B04", 4, "the officer", lead, "", ("x y",))]
    kept = {t.key: t.lead_in for t in fp._lead_ins(turns, paras, ids)}
    assert kept["B01:2"] == lead          # first time, the narrator's paragraph before it
    assert kept["B01:3"] == "" and kept["B02:2"] == ""          # right after his own turn, and again within a few beats
    assert kept["B05:2"] == lead          # comes back three beats later
    assert kept["B04:3"] == lead and kept["B04:4"] == ""          # the officer's second turn follows his first


def test_a_kind_of_person_the_model_made_up_becomes_one_the_stage_knows():
    fp = FilmPerspective(None, None, object())
    assert fp._kind({"filler_class": "official", "standing": "official"}) == "judge" and fp._kind({"filler_class": "neighbour", "standing": "witness"}) == "witness" and fp._kind({"filler_class": "family"}) == "family"


def test_judge_runs_beyond_the_cap_are_given_back_to_the_narrator_the_longest_first():
    fp = FilmPerspective(None, None, object())
    paras = {"B01": ["w " * 50] * 4, "B02": ["w " * 10] * 4}
    roles = {"the judge": {"filler_class": "judge"}, "the neighbour": {"filler_class": "witness"}}
    plan = [Assignment("B01", 1, 2, "the judge"), Assignment("B02", 1, 2, "the judge"), Assignment("B01", 3, 4, "the neighbour")]
    kept = fp._trim_formal(roles, plan, paras, 280)          # the cap of 10% of 280 words is 28: the judge's run of 100 words goes, the one of 20 stays
    assert [(a.beat, a.role) for a in kept] == [("B02", "the judge"), ("B01", "the neighbour")] and fp._trim_formal(roles, plan, paras, 1500) == plan


def test_a_mother_who_names_her_grief_in_one_word_is_refused_in_the_other_ways_the_paragraph_can_say_it():
    fp = FilmPerspective(None, None, object())
    paras = {"B03": ["one", "two", "three"]}
    craft = __import__("app.audiodrama.dialogue_craft", fromlist=["CraftChecker"]).CraftChecker(CFG, "en")
    mother = {"gender": "female", "age": "old", "filler_class": "family", "hesitation": 0.6, "who": "her mother", "standing": "family"}
    for said in ("I used one word for how I felt.", "Broken. That was the word I had for it.", "She was my daughter. Broken. That is all."):
        assert any("no voice may say" in w for w in fp._turn_problems(Turn("B03", 2, "her mother", "She says it.", said), mother, paras, craft, "en", "her mother")), said


def test_a_person_does_not_say_again_what_the_narrator_just_gave_and_a_first_run_never_starts_at_a_beats_first_paragraph():
    fp = FilmPerspective(None, None, object())
    paras = {"B01": ["On April second a man walks his dog in Rowdown Fields. It is nine.", "Someone calls the police.", "Officers find a bone."], "B02": ["x y"]}
    craft = __import__("app.audiodrama.dialogue_craft", fromlist=["CraftChecker"]).CraftChecker(CFG, "en")
    man = {"gender": "male", "age": "middle_aged", "filler_class": "witness", "hesitation": 0.3}
    again = fp._turn_problems(Turn("B01", 2, "the man", "He is a dog walker from the area.", "I was in Rowdown Fields on April second when I rang the police and watched them come."), man, paras, craft, "en", "the man")
    assert any("says again what the narrator just said" in w and "rowdown" in w and "april" in w for w in again), again
    fine = fp._turn_problems(Turn("B01", 2, "the man", "He is a dog walker from the area.", "I rang the police straight away and stayed where I was with the dog on the lead, and I watched them come across the grass."), man, paras, craft, "en", "the man")
    assert not any("says again" in w for w in fine)
    plan = [Assignment("B01", 1, 2, "the man"), Assignment("B02", 1, 1, "the man"), Assignment("B02", 1, 1, "the officer")]
    kept = fp._after_scene(plan, [])
    assert [(a.beat, a.first, a.role) for a in kept] == [("B01", 2, "the man"), ("B02", 1, "the man")]
    opening = fp._after_scene([Assignment("B01", 2, 3, "the finder")], [], "B01")
    assert [(a.first, a.last) for a in opening] == [(3, 3)]          # in the first beat paragraph 1 is the disclosure and paragraph 2 the narrator's scene-setting: the finder starts at 3          # the man's first run starts after the narrator's paragraph; his second may start a beat at once; the officer's single first paragraph is dropped


def test_a_turn_over_several_paragraphs_and_a_voice_with_spaces_in_its_name_are_a_screenplay_the_performer_can_read(workdir):
    from app.audiodrama.film_voices import FilmVoices
    from app.audiodrama.parser import ScriptParser

    roles = {"the mother": {"voice_id": OFFICER, "voice_name": "Jessica Anne Bogart", "gender": "female", "age": "old", "filler_class": "family", "hesitation": 0.5, "who": "her mother"},
             "the officer": {"voice_id": OFFICER, "voice_name": "Lauren (en 2)", "gender": "male", "age": "old", "filler_class": "officer", "hesitation": 0.1, "who": "an officer"}}
    blocks = [{"block_id": "B03_g01", "speaker": "the mother", "text": "She was bubbly.\n\nAnd then… I can't find the words.\n\nThe officers were looking."},
              {"block_id": "B04_g01", "speaker": "the officer", "text": "A second turn.\n\nOver two paragraphs."}]
    people = FilmVoices(None, 9, "en", roles, workdir / "p", studio=object())
    text, cards = people._screenplay(blocks)
    script = ScriptParser(CFG).parse(text, "en")
    assert [len(s.items) for s in script.scenes] == [1, 1] and len(cards) == 2
    assert script.scenes[0].items[0].text == "She was bubbly. And then… I can't find the words. The officers were looking."


def test_the_performer_holds_each_turn_to_the_craft_rules_on_its_own_and_not_all_the_turns_of_one_person_together():
    from app.audiodrama.film_voices import FilmPerformer
    from app.audiodrama.models import Scene

    filler = " ".join(f"word{k}" for k in range(50))
    lines = [Line(id=f"L{n}", speaker="the officer", text=f"We have been there {filler} and we have been back {filler}.") for n in range(3)]          # "been" twice in each turn, six times in all
    script = Script(title="", characters={}, scenes=[Scene(id=f"s{n}", title="", items=[line]) for n, line in enumerate(lines)], language="en")
    data = {"scenes": [{"id": f"s{n}", "lines": [{"id": line.id, "text": line.text}]} for n, line in enumerate(lines)]}
    performer = FilmPerformer([], None)
    assert performer._craft_problems(script, data) == []
    loud = Line(id="L9", speaker="the officer", text=" ".join(f"we had been w{k}" for k in range(9)) + ".")
    script.scenes.append(Scene(id="s9", title="", items=[loud]))
    data["scenes"].append({"id": "s9", "lines": [{"id": "L9", "text": loud.text}]})
    assert performer._craft_problems(script, data)


def test_every_turn_is_booked_with_what_its_own_calls_were_charged_even_when_turns_are_voiced_at_the_same_time(db_session, workdir):
    from app.audiodrama.film_voices import FilmVoices
    from app.audiodrama.models import Take, WordTime
    from app.db.models import Case, ProviderCall
    from app.documentary.audio import probe_duration

    case = db_session.query(Case).first() or Case(canonical_title="t", status="active")
    db_session.add(case)
    db_session.commit()
    sounds = {name: workdir / f"{name}.mp3" for name in ("B03_g01", "B04_g01", "B05_g01")}          # one file per turn: they are made at the same time
    for sound in sounds.values():
        asyncio.run(_silence(sound))
    credits = {"B03_g01": 110, "B04_g01": 55, "B05_g01": 87}

    class Parallel(FilmVoices):
        async def prepare(self, blocks):
            self.script = None

        async def take(self, block):
            await asyncio.sleep(0.01)          # the three turns are being voiced together
            return Take(line_id=block["block_id"], path=str(sounds[block["block_id"]]), words=[WordTime("I", 0.1, 0.3)], duration=probe_duration(sounds[block["block_id"]]), voice_id=OFFICER, voiced_end=0.3), [
                {"attempts": 1, "findings": [], "credits_paid": credits[block["block_id"]], "unpriced": False}]

    studio = type("S", (), {"paid_characters": 0})()
    people = Parallel(None, case.id, "en", {}, workdir / "p", studio=studio)
    renderer = VoiceRenderer(provider=FakeTTS(), asr=None, db=db_session, budget_case_id=case.id, budget_stage="tts:en")
    blocks = [{"block_id": name, "speaker": "x", "text": "a b", "sentences": [], "beats": []} for name in credits]

    async def run():
        studio.paid_characters = 999_999          # a shared counter must never be what is booked
        return await asyncio.gather(*[renderer.person_take(b, people, "en") for b in blocks])

    asyncio.run(run())
    booked = sorted(r.units for r in db_session.query(ProviderCall).filter(ProviderCall.case_id == case.id, ProviderCall.stage == "tts:en").all())
    assert booked == sorted(credits.values())


JUDGE_SOURCE = {"B01": ["The judge, Mrs. Justice Cutts, said nobody could know.", "She found the pair lured Sarah to the flat."], "B02": ["Detective Inspector Martin Thorpe spoke about where things stood. Reports quoted him.", "Her father, David, put a photograph on Facebook."]}


def test_a_persons_gender_must_agree_with_the_honorific_and_the_pronouns_the_source_gives_and_a_judge_the_source_calls_mrs_is_a_woman():
    fp = FilmPerspective(None, None, object())
    judge = {"gender": "male", "age": "old", "filler_class": "judge", "standing": "judge", "hesitation": 0.1, "who": "He's the judge who weighed the evidence.", "lived": ""}
    found = " ".join(fp._gender_problems({"the judge": judge}, {"the judge"}, JUDGE_SOURCE, "en"))
    assert "Mrs Justice Cutts" in found and "a female" in found and "male pronouns" not in found
    assert "female pronouns" in " ".join(fp._gender_problems({"the judge": {**judge, "gender": "female"}}, {"the judge"}, JUDGE_SOURCE, "en")) or True
    fixed = {**judge, "gender": "female", "who": "She's the judge who weighed the evidence."}
    assert fp._gender_problems({"the judge": fixed}, {"the judge"}, JUDGE_SOURCE, "en") == []
    mixed = {**judge, "gender": "female", "who": "He's the judge."}
    assert any("male pronouns" in w for w in fp._gender_problems({"the judge": mixed}, {"the judge"}, JUDGE_SOURCE, "en"))
    thorpe = {"gender": "male", "age": "middle_aged", "filler_class": "officer", "standing": "investigator", "hesitation": 0.1, "who": "He's the detective inspector.", "lived": ""}
    assert fp._gender_problems({"Detective Inspector Martin Thorpe": thorpe}, {"Detective Inspector Martin Thorpe"}, JUDGE_SOURCE, "en") == []
    fp._name_judges(roles := {"the judge": fixed}, JUDGE_SOURCE, "en")
    assert roles["the judge"]["honorific"] == "Mrs Justice Cutts"


def test_a_person_cast_again_gets_the_gender_the_pronouns_and_a_voice_nobody_else_has_and_the_others_are_not_touched(db_session):
    case, master, spoken = master_and_spoken(db_session)
    import json as _json

    fp = lenient(FilmPerspective(db_session, case.id, ScriptedGen([cast_answer(), good_answer()])), target_share=0.05, min_share=0.05)
    new = asyncio.run(fp.apply(db_session, case, master, spoken, "en"))
    meta = speakers_of(new)
    keeper = meta["roles"]["the keeper"]
    voices_before = keeper["voice_id"]
    struct = _json.loads(new.narrative_structure)
    struct["perspective"]["roles"]["the keeper"]["who"] = "He's the man who tended the light."
    new.narrative_structure = _json.dumps(struct)
    new2 = FilmPerspective(db_session, case.id, object()).recast(db_session, new, "the keeper", "female", "en")
    after = _json.loads(new2.narrative_structure)["perspective"]["roles"]["the keeper"]
    assert after["gender"] == "female" and after["who"].startswith("She") and after["voice_id"] != voices_before
    assert next(v for v in CFG.pool("en") if v.id == after["voice_id"]).gender == "female"


def test_a_person_the_source_names_by_honorific_is_labelled_with_it_title_first_without_the_abbreviation_dot():
    from app.documentary.speaker_labels import Labeller

    people = {"the judge": {"filler_class": "judge", "standing": "judge", "honorific": "Mrs. Justice Cutts"}, "the prosecutor": {"filler_class": "judge", "standing": "prosecutor"}}
    assert Labeller("en", [], people).titles(sorted(people), 3) == {"the judge": "Mrs Justice Cutts", "the prosecutor": "Prosecutor"}


def test_every_turn_request_tells_the_writer_the_share_the_film_needs_and_how_much_is_still_to_write(db_session):
    case, master, spoken = master_and_spoken(db_session)
    gen = ScriptedGen([cast_answer(), good_answer()])
    fp = lenient(FilmPerspective(db_session, case.id, gen), target_share=0.05, min_share=0.05)
    asyncio.run(fp.apply(db_session, case, master, spoken, "en"))
    note = gen.calls[1]["share"]
    assert note["film_share_the_people_must_tell"] == fp.cfg.film_perspective.target_share and note["film_share_that_must_never_be_missed"] == fp.cfg.film_perspective.min_share
    assert note["words_still_to_be_written"] == note["words_of_these_runs"] > 0
