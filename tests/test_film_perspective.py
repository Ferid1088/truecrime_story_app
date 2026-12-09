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
from app.audiodrama.film_perspective import FilmPerspective, ShareTooLow, Turn, share_report, speakers_of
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
    base = {"min_turn_words": 8, "min_share": 0.01, "target_share": 0.01, "share_rounds": 0, **updates}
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


def good_answer():
    return {"roles": [{"role": "the keeper", "gender": "male", "age": "old", "filler_class": "witness", "hesitation": 0.6, "who": "the man who tended the light and saw it go out"}],
            "turns": [{"beat": "B03", "paragraph": 2, "role": "the keeper", "lead_in": "The keeper remembers that night like this.",
                       "text": "Um... I was on the gallery, Arlo they call me, and the lamp of Marsh Light just went out over the water. I stood a long while, I did."}]}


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


def test_a_turn_replaces_its_paragraph_the_narrator_before_it_gets_the_lead_in_and_the_speaker_is_kept_with_the_new_version(db_session):
    case, master, spoken = master_and_spoken(db_session)
    gen = ScriptedGen([good_answer()])
    new = asyncio.run(lenient(FilmPerspective(db_session, case.id, gen)).apply(db_session, case, master, spoken, "en"))
    assert new.id != spoken.id and new.kind == "spoken" and new.master_version_id == master.id
    paragraphs = {s["id"]: s["text"].split("\n\n") for s in stored_sections(new)}
    assert len(paragraphs["B03"]) == 3 and paragraphs["B03"][1].startswith("Um... I was on the gallery")
    assert paragraphs["B03"][0].endswith("The keeper remembers that night like this.") and paragraphs["B02"] == [p for p in beats()[1]["text"].split("\n\n")]
    meta = speakers_of(new)
    assert meta["paragraphs"] == {"B03": {"2": "the keeper"}} and meta["roles"]["the keeper"]["voice_id"] != CFG.narrator_voice_id and meta["turns"] == 1
    again = asyncio.run(lenient(FilmPerspective(db_session, case.id, gen)).apply(db_session, case, master, new, "en"))
    assert again.id == new.id and len(gen.calls) == 1


def test_a_language_that_is_not_configured_keeps_its_narrator_alone(db_session):
    case, master, spoken = master_and_spoken(db_session)
    gen = ScriptedGen([good_answer()])
    assert asyncio.run(FilmPerspective(db_session, case.id, gen).apply(db_session, case, master, spoken, "ko")).id == spoken.id and gen.calls == []


def test_a_turn_with_a_lost_fact_digits_a_question_a_date_or_a_repeat_is_refused_and_a_turn_that_cannot_be_repaired_is_dropped_and_recorded(db_session):
    case, master, spoken = master_and_spoken(db_session)
    bad = good_answer()
    bad["turns"][0]["text"] = "Um... I saw 3 lamps go out on the second of April, lamp, lamp, lamp? Who knows."
    gen = ScriptedGen([bad])
    fp = lenient(FilmPerspective(db_session, case.id, gen))
    with pytest.raises(ShareTooLow):
        asyncio.run(fp.apply(db_session, case, master, spoken, "en"))
    assert len(gen.calls) >= CFG.film_perspective.max_rounds + 1
    refusal = " ".join(gen.calls[1]["your_last_answer_was_refused_fix_this"])
    assert "digits" in refusal and "question" in refusal and "calendar date" in refusal and "missing" in refusal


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
    assert CFG.film_perspective.min_share >= 0.5 and CFG.film_perspective.max_turn_words >= 160 and CFG.film_perspective.min_turn_words >= 40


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
    long_grief = fp._turn_problems(Turn("B03", 2, "the mother", "She says it.", "Um... I remember that she always came home late on the bus and rang me from the corner of the street every single evening without fail."), mother, paras, craft, "en")
    assert any("sentences of" in w for w in long_grief)
    roles = {"the detective": expert, "the mother": mother}
    turns = [Turn("B03", 2, "the detective", "He says it.", "I saw it."), Turn("B04", 2, "the detective", "He says it.", "I saw it.")]
    found = fp._problems(turns, roles, paras, list(paras), list(paras)[2:5], "en")
    assert any(where == "roles" and "officers, examiners or judges" in why for where, why in found)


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


def test_a_chunk_where_the_people_tell_less_than_the_target_is_sent_back_for_more_and_longer_turns():
    fp = FilmPerspective(None, None, object())
    paras = {f"B{n:02d}": ["one two three four five six seven eight nine ten"] * 3 for n in range(1, 11)}
    ids = list(paras)
    found = fp._problems([], {}, paras, ids, ids, "en")
    assert any(where == "turns" and "ADD turns" in why and "at least 50%" in why for where, why in found)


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

            return Take(line_id=block["block_id"], path=str(sound), words=[WordTime("I", 0.1, 0.3), WordTime("was", 0.3, 0.6)], duration=probe_duration(sound), voice_id=OFFICER, voiced_end=0.6), []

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
