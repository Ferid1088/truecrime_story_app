"""The two model stages: the writer's screenplay must be readable by the program, the director's plan must pass the planner's checks, and both are registered like every agent."""

import asyncio
import json

import pytest
from audiodrama_support import FIXTURE, SAMPLE_PLAN, FakeGen, install_test_pool

from app.audiodrama.agents import DirectorError, DramaWriter, InteractionDirector, drama_prefix
from app.audiodrama.parser import ScriptParser
from app.audiodrama.source import ActSource, CaseSource
from app.core.ai_config import REQUIRED_ROLES, ai_config
from app.core.prompts import prompt
from app.providers.generation.base import GenerationResult


def test_both_stages_are_agents_with_a_role_a_model_and_a_prompt_file():
    for agent in ("drama_writer", "interaction_director"):
        assert agent in REQUIRED_ROLES and ai_config.agents[agent].role == agent and ai_config.model_for(agent)
        assert prompt(ai_config.agents[agent].prompt).strip()
    assert ai_config.agents["drama_writer"].output == "text" and ai_config.agents["interaction_director"].output == "json"
    assert "street" in prompt("audiodrama/drama_writer") and "No bracketed tags" not in prompt("audiodrama/drama_writer") and "Plain text only" in prompt("audiodrama/drama_writer")


@pytest.fixture(autouse=True)
def test_pool(monkeypatch):
    install_test_pool(monkeypatch)


ACT_ONE = FIXTURE.read_text(encoding="utf-8").split("پایانِ بخش اول")[0]
ACT_TWO = """=====================================================================
صحنه ۲ — تماس
=====================================================================

اپراتور  «آروم»
  همونجا بمونید.
"""


def source_of(acts):
    full = source()
    return CaseSource(case_id=0, plan_id=1, final_id=2, central_question="q", last_answer="a", withheld_names=full.withheld_names, acts=full.acts[:acts] if acts == 1 else full.acts)


def source(**changes):
    acts = [ActSource(id="act1", plan={"id": "act1", "title": "Under the sheet", "open_loops": ["Whose remains?"], "resolved_loops": []}, text="English act one", words=300),
            ActSource(id="act2", plan={"id": "act2", "title": "The name", "open_loops": ["Who did it?"], "resolved_loops": ["Whose remains?"]}, text="English act two", words=100)]
    return CaseSource(case_id=0, plan_id=1, final_id=2, central_question="What lay under the sheet?", last_answer="He did.",
                      withheld_names=[{"name": "Sarah", "role": "victim", "reveal_act": "act2"}], acts=acts, **changes)


VOICES = [{"name": "George", "id": "g" * 20}]


def writer(gen, **limits):
    """A writer whose drama checks are relaxed to `limits` (the sample is a short fixture, not a full-cast drama)."""
    w = DramaWriter(gen=gen)
    w.cfg = w.cfg.model_copy(update={"narrator_share_max": 0.99, "min_speaking_roles": 1, "max_role_share": 1.0, "min_act_words_share": 0.0, "min_cutoffs_per_100_lines": 0, "min_cutoffs_per_act_per_100_lines": 0, **limits})
    return w


def test_the_screenplay_is_written_act_by_act_from_the_plan_and_each_act_sees_the_questions_still_open():
    gen = FakeGen(screenplay=[ACT_ONE, ACT_TWO])
    text, script = asyncio.run(writer(gen).write_acts(source(), "fa", {"name": "Bill", "id": "p" * 20}, VOICES, 20))
    first, second = gen.calls[0][1], gen.calls[1][1]
    assert first["first_act"] and not second["first_act"] and second["scene_start"] == 2
    assert first["act_source"] == "English act one" and second["act_source"] == "English act two" and first["withheld_names"][0]["name"] == "Sarah"
    assert [first["target_words"], second["target_words"]] == [2250, 750]                 # 20 minutes of 150 words, shared by the words of the English acts
    assert first["so_far"]["open_questions"] == [] and second["so_far"]["open_questions"] == ["Whose remains?"]
    assert "همونجا بمونید" in text and [s.id for s in script.scenes] == ["S1", "S2"]


def test_an_act_that_the_program_cannot_read_is_asked_for_again_once_with_the_reason():
    gen = FakeGen(screenplay=["nothing to read here", ACT_ONE, ACT_TWO])
    asyncio.run(writer(gen).write_acts(source(), "fa", {"name": "Bill", "id": "p" * 20}, VOICES, 20))
    assert "your_last_text_was_refused_fix_this" not in gen.calls[0][1] and "could not be read" in gen.calls[1][1]["your_last_text_was_refused_fix_this"][0]


def test_an_act_that_stays_unreadable_is_an_error():
    with pytest.raises(DirectorError, match=f"was refused after {ai_config.audiodrama_settings().act_retries + 1} tries"):
        asyncio.run(writer(FakeGen(screenplay="nope")).write_acts(source(), "fa", {}, [], 5))


def script():
    return ScriptParser().parse(FIXTURE.read_text(encoding="utf-8"))


def test_the_directors_answer_becomes_a_plan_with_interactions_sounds_and_traits():
    plan = asyncio.run(InteractionDirector(gen=FakeGen(plan=SAMPLE_PLAN)).direct(script()))
    assert plan.interactions["L004"].type.value == "hard_interruption" and "cuts in" in plan.interactions["L004"].reason
    assert plan.sounds["C001"].role == "bed" and plan.sounds["C001"].until == "scene_end" and plan.sounds["C002"].role == "event"
    assert plan.profiles["اپراتور"]["impulsiveness"] == 0.9


def test_the_director_sees_the_script_as_data_with_ids_and_is_asked_again_with_the_problems_of_a_bad_plan():
    bad = {"interactions": [{"line_id": "L004", "type": "hard_interruption", "reason": ""}], "sounds": SAMPLE_PLAN["sounds"]}
    gen = FakeGen(plan=[bad, SAMPLE_PLAN])
    plan = asyncio.run(InteractionDirector(gen=gen).direct(script()))
    first, second = gen.calls[0][1], gen.calls[1][1]
    assert [i["id"] for i in first["items"] if i["type"] == "line"] == ["L001", "L002", "L003", "L004", "L005"]
    assert "your_last_plan_had_these_problems_fix_them" not in first and any("no reason" in p for p in second["your_last_plan_had_these_problems_fix_them"])
    assert plan.interactions["L004"].reason


def test_a_director_who_keeps_giving_a_bad_plan_is_an_error_naming_the_problem():
    bad = {"interactions": [], "sounds": []}
    with pytest.raises(DirectorError, match="no sound given"):
        asyncio.run(InteractionDirector(gen=FakeGen(plan=bad)).direct(script()))


def test_the_source_splits_the_english_final_by_its_act_markers():
    from app.audiodrama.source import split_acts

    assert split_acts("[[ACT:act1]]\nOne.\n\n[[ACT:act2]]\nTwo.") == {"act1": "One.", "act2": "Two."}


def test_the_drama_is_saved_as_a_version_of_the_case_under_the_english_final_it_was_written_from(db_session):
    from app.audiodrama.versions import DRAMA, save_drama
    from app.db.models import Case

    case = Case(canonical_title="Drama case", slug="drama-case", language="en")
    db_session.add(case)
    db_session.commit()
    script = ScriptParser().parse(FIXTURE.read_text(encoding="utf-8"))
    row = save_drama(db_session, case, source(), "the screenplay", script, "fa", {"minutes": 20})
    assert row.kind == DRAMA and row.language == "fa" and row.status == "ready" and row.master_version_id == 2 and row.story_plan_id == 1
    assert row.story_text == "the screenplay" and '"minutes": 20' in row.critic_notes


CAST = """Play
Cast
راوی  Bill pqHfZKP75CvOlQylNhV4 narrator
زن  Rachel 21m00Tcm4TlvDq8ikWAM the woman
اپراتور  Charlotte XB0fDUnXU5powFXDhCwa call-taker
کارآگاه  George JBFqnCBsd6RMkjVDRZzb detective
همسایه  Charlie IKne3meq5aSn9XLyUdCD neighbour
پزشک  Clyde 2EiwWnXFnvU5JabPnv8n pathologist
"""
SCENE = """=====
Scene 1 — x
=====
{lines}
"""


def speech(role, words):
    return f"{role}  «x»\n  {' '.join(['word'] * words)}\n"


def drama(narrator_words, roles=("زن", "اپراتور", "کارآگاه", "همسایه", "پزشک"), cast=True):
    return (CAST if cast else "") + SCENE.format(lines=speech("راوی", narrator_words) + "".join(speech(r, 10) for r in roles))


def test_an_act_with_too_much_narrator_is_asked_for_again_with_the_share_and_a_good_one_is_kept():
    gen = FakeGen(screenplay=[drama(200), drama(10)])
    text, script = asyncio.run(writer(gen, narrator_share_max=0.35, min_speaking_roles=5).write_acts(source_of(1), "fa", {"name": "Bill", "id": "p" * 20}, VOICES, 5))
    assert "the narrator has" in gen.calls[1][1]["your_last_text_was_refused_fix_this"][0] and [r for r, _ in gen.calls].count("drama_writer") == 2
    assert len({line.speaker for line in script.lines()}) == 6


def test_a_drama_with_fewer_voices_than_the_minimum_is_refused_before_the_reviewer_is_called():
    gen = FakeGen(screenplay=drama(10, roles=("زن", "اپراتور")))
    with pytest.raises(DirectorError, match="only 2 voices speak besides the narrator; at least 5"):
        asyncio.run(writer(gen, narrator_share_max=0.5, min_speaking_roles=5).write_acts(source_of(1), "fa", {"name": "Bill", "id": "p" * 20}, VOICES, 5))
    assert all(role == "drama_writer" for role, _ in gen.calls)


def test_a_withheld_name_in_an_act_before_its_reveal_is_refused():
    leaking = drama(10).replace("word word", "Sarah word", 1)
    gen = FakeGen(screenplay=[leaking, drama(10), drama(10, cast=False)])
    asyncio.run(writer(gen).write_acts(source_of(2), "fa", {"name": "Bill", "id": "p" * 20}, VOICES, 5))
    assert "Sarah" in gen.calls[1][1]["your_last_text_was_refused_fix_this"][0]


def test_the_drama_limits_are_config_values():
    cfg = ai_config.audiodrama_settings()
    assert 0.2 <= cfg.narrator_share_max <= 0.4 and cfg.min_speaking_roles >= 5 and cfg.act_retries >= 1


def test_the_writer_is_told_to_stage_scenes_with_several_voices_and_to_mark_the_dramatisation():
    text = prompt("audiodrama/drama_writer")
    assert "DRAMATISATION" in text and "narrator_share_max" in prompt("audiodrama/act_task") and "before her death" in text
    assert "Facts stay true" in text and "Keep back what the story keeps back" in text and text.count("narrator only bridges") == 1


def test_one_person_talking_most_of_an_act_and_an_act_far_below_its_length_are_refused():
    one_voice = drama(10, roles=("کارآگاه",) * 5)
    gen = FakeGen(screenplay=[one_voice, drama(10)])
    asyncio.run(writer(gen, max_role_share=0.5).write_acts(source_of(1), "fa", {"name": "Bill", "id": "p" * 20}, VOICES, 5))
    assert "کارآگاه has 83%" in gen.calls[1][1]["your_last_text_was_refused_fix_this"][0]
    with pytest.raises(DirectorError, match="the act has 60 spoken words; it needs about 750"):
        asyncio.run(writer(FakeGen(screenplay=drama(10)), min_act_words_share=0.5).write_acts(source_of(1), "fa", {"name": "Bill", "id": "p" * 20}, VOICES, 5))


def test_the_street_voice_block_of_the_language_reaches_the_writer_prompt_and_the_narrator_is_the_only_formal_voice():
    persian, german = drama_prefix("fa"), drama_prefix("it")         # a language with no voice block of its own gets the plain one
    assert "می‌خوام" in persian and "لذا" in persian and "NATIVE CORRECTIONS" in persian and "THE LANGUAGE OF THE STREET" not in persian
    assert "THE LANGUAGE OF THE STREET" in german and "می‌خوام" not in german
    assert "The narrator is a storyteller talking to a friend" in persian and "سپس" in persian and len(prompt("audiodrama/drama_writer").split()) < 1050
    gen = FakeGen(screenplay=[ACT_ONE, ACT_TWO])
    asyncio.run(writer(gen).write_acts(source(), "fa", {"name": "Bill", "id": "p" * 20}, VOICES, 20))


def test_the_reviewer_is_told_to_flag_written_character_lines_and_a_formal_narrator():
    from app.documentary.native import review_system_prompt

    assert "sounds written, translated from English or formal" in review_system_prompt("fa") and "talking to a friend" in review_system_prompt("fa") and "without a sentence mark" in review_system_prompt("fa")


def test_a_later_act_may_add_a_person_to_the_cast_with_a_cast_block_that_the_drama_keeps_once():
    from app.audiodrama.agents import with_new_cast

    act_two = "Cast\nپزشک  Clyde 2EiwWnXFnvU5JabPnv8n pathologist\nزن  Rachel 21m00Tcm4TlvDq8ikWAM again\n" + ACT_TWO.replace("اپراتور  «آروم»", "پزشک  «آروم»")
    opening, scenes = with_new_cast(ACT_ONE, act_two)
    assert opening.count("پزشک  Clyde") == 1 and "Cast" not in scenes.splitlines()[0] and scenes.lstrip().startswith("=")
    gen = FakeGen(screenplay=[ACT_ONE, act_two])
    _text, script = asyncio.run(writer(gen).write_acts(source(), "fa", {"name": "Bill", "id": "p" * 20}, VOICES, 20))
    assert "پزشک" in script.characters and script.lines()[-1].speaker == "پزشک"


def test_the_first_spoken_line_is_the_config_disclaimer_inserted_after_the_review_and_the_characters_get_the_spoken_form():
    text = drama(10).replace("راوی  «x»\n  word", "راوی  «x»\n  شاید را word", 1).replace("زن  «x»\n  word", "زن  «x»\n  اون را word", 1)
    gen = FakeGen(screenplay=[text])
    out, script = asyncio.run(writer(gen).write_acts(source_of(1), "fa", {"name": "Bill", "id": "p" * 20}, VOICES, 5))
    notice = ai_config.audiodrama_settings().disclaimer["fa"]
    first = script.lines()[0]
    assert first.speaker == "راوی" and first.text == notice.text == "این نمایش، اقتباسی از یک پروندهٔ واقعی است." and "بازسازی" not in out
    narrator_line = script.lines()[1]
    assert "را" in narrator_line.text.split() and all("را" not in line.text.split() for line in script.lines() if line.speaker != "راوی")
    assert any("رو" in line.text.split() for line in script.lines() if line.speaker != "راوی")


def test_every_production_language_has_its_disclaimer_in_config_and_none_says_reconstruction():
    cfg = ai_config.audiodrama_settings()
    for language in ai_config.multilingual.producible_languages:
        assert cfg.disclaimer[language].text.strip() and cfg.disclaimer[language].tone.strip()
    assert "بازسازی" not in prompt("audiodrama/drama_writer") + prompt("audiodrama/act_task")


def test_an_act_with_too_few_cut_off_lines_is_asked_for_again():
    tense = drama(10).replace("word word word word word word word word word word\n", "word word word—\n", 2)
    gen = FakeGen(screenplay=[drama(10), tense])
    asyncio.run(writer(gen, min_cutoffs_per_act_per_100_lines=30, cutoff_check_min_lines=3).write_acts(source_of(1), "fa", {"name": "Bill", "id": "p" * 20}, VOICES, 5))
    assert "cut off by the next voice" in gen.calls[1][1]["your_last_text_was_refused_fix_this"][0]


NARRATOR_ACT = """=====
Scene 1 — x
=====
راوی  «آرام»
  سپس مأمورها اطراف را بررسی نمودند. همچنین پس از آن بقایا به آزمایشگاه منتقل گردید.
زن  «x»
  سلام، من اینجام.
"""


def test_a_bookish_narrator_is_a_finding_with_numbers_and_a_spoken_one_is_not():
    import json as _json

    from app.audiodrama.balance import narrator_problems, narrator_style
    from app.audiodrama.settings import NarratorStyle

    real = NarratorStyle(**_json.loads(open("config/parameters/audiodrama.json", encoding="utf-8").read())["audiodrama"]["narrator_style"])
    cfg = ai_config.audiodrama_settings().model_copy(update={"narrator_style": real})
    formal = ScriptParser().parse(NARRATOR_ACT.replace("=====\nScene", "نمایش\nCast\nراوی  Bill pqHfZKP75CvOlQylNhV4 narrator\nزن  Rachel 21m00Tcm4TlvDq8ikWAM a\n=====\nScene", 1), "fa")
    now = narrator_style(formal.lines(), formal, cfg)
    assert now["markers"] >= 4 and now["ra"] == 1 and now["markers_per_100_words"] > 1
    assert len(narrator_problems(formal.lines(), formal, cfg)) >= 2
    spoken = ScriptParser().parse(NARRATOR_ACT.replace("سپس مأمورها اطراف را بررسی نمودند. همچنین پس از آن بقایا به آزمایشگاه منتقل گردید.", "مأمورها اطراف رو گشتن. بعدش بقایا رو بردن آزمایشگاه.").replace("=====\nScene", "نمایش\nCast\nراوی  Bill pqHfZKP75CvOlQylNhV4 narrator\nزن  Rachel 21m00Tcm4TlvDq8ikWAM a\n=====\nScene", 1), "fa")
    assert narrator_problems(spoken.lines(), spoken, cfg) == []


def test_the_month_may_is_written_mey_by_code_in_every_line_and_fog_stays(monkeypatch):
    text = ACT_ONE.replace("دوم آوریل", "دوم مه").replace("یکی داره می‌گرده.", "در مه فرو رفت.")
    gen = FakeGen(screenplay=[text])
    out, script = asyncio.run(writer(gen).write_acts(source_of(1), "fa", {"name": "Bill", "id": "p" * 20}, VOICES, 5))
    assert "دوم مِی" in out and "در مه فرو رفت" in out and "دوم مه" not in out


def test_the_narrators_lines_are_rewritten_in_one_pass_keeping_numbers_and_the_other_lines():
    class NarratorGen(FakeGen):
        async def generate_structured(self, role, system, user, **extra):
            if role != "drama_writer":
                return await super().generate_structured(role, system, user, **extra)
            self.calls.append((role, json.loads(user)))
            ids = [row["id"] for row in json.loads(user)["lines"]]
            data = {"lines": [{"id": ids[0], "text": "بیرون یه چیزی بود."}] + [{"id": i, "text": "۹۹ تا"} for i in ids[1:]]}
            return data, GenerationResult(text=json.dumps(data), model="fake", provider="fake")

    text = FIXTURE.read_text(encoding="utf-8").split("پایانِ بخش اول")[0]
    script = ScriptParser().parse(text, "fa")
    narrator = [i for i in script.lines() if script.characters[i.speaker].is_narrator]
    others = [i.text for i in script.lines() if not script.characters[i.speaker].is_narrator]
    gen = NarratorGen(screenplay="")
    new_text, record = asyncio.run(writer(gen).rewrite_narrator(script, text, "fa"))
    sent = [c for c in gen.calls if c[0] == "drama_writer"][0][1]["lines"]
    assert [row["id"] for row in sent] == [i.id for i in narrator if i.text != ai_config.audiodrama_settings().disclaimer["fa"].text]
    assert record["changed"] == [narrator[0].id] and "بیرون یه چیزی بود." in new_text and len(record["kept_original"]) == len(narrator) - 1
    assert [i.text for i in ScriptParser().parse(new_text, "fa").lines() if i.speaker not in {n.speaker for n in narrator}] == others


def test_a_written_drama_is_revised_without_a_new_draft_narrator_month_spoken_forms_and_cast_by_rank():
    class ReviseGen(FakeGen):
        async def generate_structured(self, role, system, user, **extra):
            if role != "drama_writer":
                return await super().generate_structured(role, system, user, **extra)
            rows = json.loads(user)["lines"]
            data = {"lines": [{"id": r["id"], "text": r["text"].replace("دوم آوریل", "دوم مه") if "آوریل" in r["text"] else r["text"]} for r in rows]}
            return data, GenerationResult(text=json.dumps(data), model="fake", provider="fake")

    text = FIXTURE.read_text(encoding="utf-8").split("پایانِ بخش اول")[0]
    out, record = asyncio.run(writer(ReviseGen(screenplay="")).revise(text, "fa", {"rexsZJO2OhnY5Ihuqj89": "male"}))
    assert record["may_lines_changed"] >= 1 and "دوم مِی" in out and "دوم مه" not in out
    assert set(record["cast"]) >= {"اپراتور"} and record["narrator_after"]["words"] > 0 and ScriptParser().parse(out, "fa")
