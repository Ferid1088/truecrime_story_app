"""The cast of a drama speaks the drama's language (voices labelled for it), the tone of a line acts its emotion through one audio tag that is not a word of the line, and every
line carries the punctuation a voice needs for rhythm."""

from __future__ import annotations

import asyncio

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


def test_a_persian_role_voiced_by_an_english_voice_is_a_finding_and_a_persian_pool_voice_is_not():
    english = ScriptParser().parse(screenplay(ENGLISH_VOICES["Rachel"], ["آرام"]), "fa")
    persian = ScriptParser().parse(screenplay(CFG.voices_by_language["fa"][0].id, ["آرام"]), "fa")
    assert any("زن" in p and "not a fa voice" in p for p in cast_problems(english, CFG))
    assert cast_problems(persian, CFG) == []


def test_the_fa_pool_holds_no_english_voice_has_distinct_voices_and_a_source_for_every_label():
    pool = CFG.voices_by_language["fa"]
    assert not {v.id for v in pool} & (set(ENGLISH_VOICES.values()) | {CFG.narrator_voice_id})
    assert len({v.id for v in pool}) == len(pool) >= 8 and {"male", "female"} <= {v.gender for v in pool} and {"old", "young"} <= {v.age for v in pool}
    assert all(v.label_source.strip() for v in pool)


def test_a_language_without_a_cast_pool_has_no_drama_yet():
    script = ScriptParser().parse(screenplay(ENGLISH_VOICES["Rachel"], ["آرام"]), "de")
    assert "has no cast voices for 'de'" in cast_problems(script, CFG)[0]


def test_the_tone_maps_to_a_whitelisted_tag_the_strongest_emotions_first_and_never_more_than_the_share():
    tones = ["با بغض", "فریاد", "آرام", "عصبانی", "زیر لب", "آرام", "آرام", "آرام", "آرام", "آرام", "آرام", "آرام"]
    script = ScriptParser().parse(screenplay(CFG.voices_by_language["fa"][0].id, tones), "fa")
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
    script = ScriptParser().parse(screenplay(CFG.voices_by_language["fa"][0].id, ["فریاد", "آرام"]), "fa")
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
    parsed = ScriptParser().parse(screenplay(CFG.voices_by_language["fa"][0].id, ["آرام"]).replace("سلام، من اینجام.", text), "fa")
    assert parsed.lines()[0].text == text


def test_the_writer_prompt_names_the_acted_tone_words_of_the_config_and_the_pool_voices_the_writer_sees():
    from app.audiodrama.agents import cast_pool, drama_prefix

    prefix = drama_prefix("fa")
    assert "ACTED TONES" in prefix and "زمزمه" in prefix and "25%" in prefix
    assert [v["name"] for v in cast_pool("fa")] == [v.name for v in CFG.voices_by_language["fa"]] and cast_pool("de") == []


def test_a_drama_prefix_without_tags_has_no_acted_tone_block(monkeypatch):
    from app.audiodrama.agents import drama_prefix

    monkeypatch.setattr(CFG.audio_tags, "enabled", False)
    assert "ACTED TONES" not in drama_prefix("fa")


def test_a_pool_voice_whose_label_cannot_be_read_is_in_the_pool_only_by_the_owners_approval_recorded_in_its_entry():
    pool = {v.name: v for v in CFG.voices_by_language["fa"]}
    assert pool["Mohsen"].id == "rexsZJO2OhnY5Ihuqj89" and "OWNER APPROVED" in pool["Mohsen"].label_source
    unapproved = [v.name for v in pool.values() if "OWNER APPROVED" not in v.label_source and not any(k in v.label_source for k in ("voice library card", "directory"))]
    assert unapproved == [], "every other pool voice has a library label as its source"
