"""The cast of a drama speaks the drama's language (voices labelled for it), the tone of a line acts its emotion through one audio tag that is not a word of the line, and every
line carries the punctuation a voice needs for rhythm."""

from __future__ import annotations

import asyncio

import pytest
from audiodrama_support import FakeVoices

from app.audiodrama.balance import cast_problems, punctuation_problems
from app.audiodrama.models import Character, Line
from app.audiodrama.parser import ScriptParser
from app.audiodrama.studio import TakeStudio
from app.audiodrama.tags import assign_tags, spoken_text
from app.core.ai_config import ai_config

CFG = ai_config.audiodrama_settings()
ENGLISH_VOICES = {"George": "JBFqnCBsd6RMkjVDRZzb", "Rachel": "21m00Tcm4TlvDq8ikWAM", "Charlie": "IKne3meq5aSn9XLyUdCD", "Charlotte": "XB0fDUnXU5powFXDhCwa",
                  "Clyde": "2EiwWnXFnvU5JabPnv8n"}


def screenplay(voice_id: str, tones: list[str]) -> str:
    speeches = "\n".join(f"زن  «{tone}»\n  سلام، من اینجام.\n" for tone in tones)
    return f"نمایش\nCast\nراوی  Bill {CFG.narrator_voice_id} narrator\nزن  Voice {voice_id} a woman\n=====\nScene 1 — x\n=====\n{speeches}"


def test_a_role_voiced_by_a_voice_outside_the_ranking_is_a_finding_and_a_ranked_voice_is_not():
    outside = ScriptParser().parse(screenplay(ENGLISH_VOICES["George"] if ENGLISH_VOICES["George"] not in {v.id for v in CFG.voice_ranking} else "a" * 20, ["آرام"]), "fa")
    ranked = ScriptParser().parse(screenplay(CFG.voice_ranking[0].id, ["آرام"]), "fa")
    assert any("زن" in p and "not in the voice ranking" in p for p in cast_problems(outside, CFG))
    assert cast_problems(ranked, CFG) == []


def test_the_ranking_holds_exactly_twenty_unique_voices_in_rank_order_with_a_spread_of_gender_and_age():
    ranking = CFG.voice_ranking
    assert len(ranking) == len({v.id for v in ranking}) == 20 and [v.rank for v in ranking] == list(range(1, 21))
    assert CFG.narrator_voice_id not in {v.id for v in ranking}
    assert {"male", "female"} == {v.gender for v in ranking} and sum(v.gender == "female" for v in ranking) >= 8 and {"young", "middle_aged", "old"} <= {v.age for v in ranking}
    assert all("proxies" in v.notes for v in ranking)


def test_a_ranking_of_nineteen_voices_or_with_a_repeated_id_is_refused_when_the_config_loads():
    from pydantic import ValidationError

    from app.audiodrama.settings import AudioDramaConfig

    data = CFG.model_dump()
    data["voice_ranking"] = data["voice_ranking"][:19]
    with pytest.raises(ValidationError, match="exactly 20 voices"):
        AudioDramaConfig(**data)
    data = CFG.model_dump()
    data["voice_ranking"][1]["id"] = data["voice_ranking"][0]["id"]
    with pytest.raises(ValidationError, match="unique ids"):
        AudioDramaConfig(**data)


def test_every_language_gets_the_same_ranked_pool_and_the_narrator_is_not_in_it():
    from app.audiodrama.agents import cast_pool

    assert cast_pool("fa") == cast_pool("de") == cast_pool() and [v["name"] for v in cast_pool("fa")] == [v.name for v in CFG.voice_ranking]


def cast_script(roles):
    """roles: (role, a voice id of the role's gender, words, scenes)."""
    cast = "".join(f"{role}  V {voice} d\n" for role, voice, _, _ in roles)
    scenes = {}
    for role, _, words, in_scenes in roles:
        for scene in in_scenes:
            scenes.setdefault(scene, []).append(f"{role}  «x»\n  {' '.join(['كلمه'] * words)}.\n")
    body = "".join(f"=====\nScene {n} — x\n=====\n" + "".join(lines) for n, lines in sorted(scenes.items()))
    return ScriptParser().parse(f"نمایش\nCast\nراوی  Bill {CFG.narrator_voice_id} narrator\n{cast}{body}", "fa")


def test_the_roles_that_speak_most_get_the_best_ranked_voices_of_their_gender():
    from app.audiodrama.balance import assign_voices

    male, female = [v for v in CFG.voice_ranking if v.gender == "male"], [v for v in CFG.voice_ranking if v.gender == "female"]
    script = cast_script([("کم", male[5].id, 5, [1]), ("زیاد", male[3].id, 90, [1, 2]), ("خانم", female[4].id, 40, [1]), ("وسط", male[7].id, 30, [2])])
    given = assign_voices(script, CFG)
    assert given["زیاد"] == male[0].id and given["وسط"] == male[1].id and given["کم"] == male[2].id and given["خانم"] == female[0].id


def test_one_voice_plays_two_roles_only_when_they_never_speak_in_the_same_scene():
    from app.audiodrama.balance import assign_voices

    female = [v for v in CFG.voice_ranking if v.gender == "female"]
    roles = [(f"نقش{n}", female[0].id, 10 + n, [n]) for n in range(1, len(female) + 3)]            # more women than women's voices, each in a scene of her own
    given = assign_voices(cast_script(roles), CFG)
    assert len(set(given.values())) == len(female) and all(CFG.voice_ranking[[v.id for v in CFG.voice_ranking].index(i)].gender == "female" for i in given.values())
    crowded = [(f"نقش{n}", female[0].id, 10 + n, [1]) for n in range(1, len(female) + 2)]            # all in one scene: not enough voices
    with pytest.raises(ValueError, match="no voice of the ranking is free"):
        assign_voices(cast_script(crowded), CFG)


def test_the_cast_rows_of_the_text_follow_the_assignment(tmp_path):
    from app.audiodrama.balance import assign_voices, recast_text

    male = [v for v in CFG.voice_ranking if v.gender == "male"]
    text = screenplay(male[6].id, ["آرام"])
    script = ScriptParser().parse(text, "fa")
    new = recast_text(text, script, assign_voices(script, CFG), CFG)
    assert f"زن  {male[0].name} {male[0].id} a woman" in new and male[6].id not in new
    assert ScriptParser().parse(new, "fa").characters["زن"].voice_id == male[0].id


def test_the_tone_maps_to_a_whitelisted_tag_the_strongest_emotions_first_and_never_more_than_the_share():
    tones = ["با بغض", "فریاد", "آرام", "عصبانی", "زیر لب", "آرام", "آرام", "آرام", "آرام", "آرام", "آرام", "آرام"]
    script = ScriptParser().parse(screenplay(CFG.voice_ranking[0].id, tones), "fa")
    tagged = {line.tone: line.tag for line in script.lines() if line.tag}
    limit = int(CFG.audio_tags.max_share * len(tones))
    assert limit == 3 and tagged == {"با بغض": "[crying]", "فریاد": "[shouting]", "عصبانی": "[angry]"}, "crying, shouting and anger outrank a whisper when only three lines may be acted"
    assert set(CFG.audio_tags.tags.values()) == {"[whispers]", "[angry]", "[crying]", "[shouting]", "[slowly]"}
    assert all(line.text == "سلام، من اینجام." for line in script.lines()), "the words of a line never carry the tag"


def test_the_tag_goes_in_front_of_the_words_to_the_voice_and_is_no_word_of_the_take(tmp_path):
    voices = FakeVoices()
    studio = TakeStudio(tmp_path, voices)
    line = Line(id="L001", speaker="زن", text="نه، این درست نیست.", tone="با بغض", tag="[crying]")
    take = asyncio.run(studio.take(Character(key="زن", voice_id="a" * 20), line, "fa"))
    assert voices.requests[0].text == "[crying] نه، این درست نیست." == spoken_text(line)
    assert [w.text for w in take.words][0] == "نه،" and len(take.words) == 4 and studio.paid_characters == len("[crying] نه، این درست نیست.")


def test_a_line_without_a_tone_to_act_is_voiced_as_plain_text(tmp_path):
    voices = FakeVoices()
    line = Line(id="L001", speaker="زن", text="سلام.", tone="آرام")
    asyncio.run(TakeStudio(tmp_path, voices).take(Character(key="زن", voice_id="a" * 20), line, "fa"))
    assert voices.requests[0].text == "سلام."


def test_tags_can_be_switched_off_in_config(monkeypatch):
    monkeypatch.setattr(CFG.audio_tags, "enabled", False)
    script = ScriptParser().parse(screenplay(CFG.voice_ranking[0].id, ["فریاد", "آرام"]), "fa")
    assign_tags(script, CFG)
    assert not any(line.tag for line in script.lines())


def line(text):
    return Line(id="L1", speaker="x", text=text)


def test_a_line_without_a_sentence_mark_and_a_long_run_without_a_comma_are_findings_and_a_punctuated_line_is_not():
    assert punctuation_problems([line("سلام، من اینجام؟"), line("برو… نه!"), line("نمی‌دونم—")], CFG) == []
    bare = punctuation_problems([line("سلام من اینجام")], CFG)
    assert "end without a sentence mark" in bare[0]
    long_run = punctuation_problems([line("من دیروز رفتم خونه و بعد دیدم که در باز بود و کسی توی اتاق نشسته بود و هیچی نگفت.")], CFG)
    assert "without a comma or a stop" in long_run[0] and "add commas" in long_run[0]


def test_the_text_the_voice_gets_keeps_the_punctuation_of_the_line(tmp_path):
    voices = FakeVoices()
    text = "نه... نه، این—چی؟ باشه!"
    asyncio.run(TakeStudio(tmp_path, voices).take(Character(key="زن", voice_id="a" * 20), Line(id="L1", speaker="زن", text=text), "fa"))
    assert voices.requests[0].text == text
    parsed = ScriptParser().parse(screenplay(CFG.voice_ranking[0].id, ["آرام"]).replace("سلام، من اینجام.", text), "fa")
    assert parsed.lines()[0].text == text


def test_the_writer_prompt_names_the_acted_tone_words_of_the_config_and_the_pool_voices_the_writer_sees():
    from app.audiodrama.agents import cast_pool, drama_prefix

    prefix = drama_prefix("fa")
    assert "ACTED TONES" in prefix and "زمزمه" in prefix and "25%" in prefix
    assert [v["name"] for v in cast_pool("fa")] == [v.name for v in CFG.voice_ranking]


def test_a_drama_prefix_without_tags_has_no_acted_tone_block(monkeypatch):
    from app.audiodrama.agents import drama_prefix

    monkeypatch.setattr(CFG.audio_tags, "enabled", False)
    assert "ACTED TONES" not in drama_prefix("fa")
