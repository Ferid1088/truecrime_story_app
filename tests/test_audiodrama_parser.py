"""The screenplay parser reads the owner's script format: cast table, scenes, cues, speeches, pauses in words and digits."""

import pytest
from audiodrama_support import FIXTURE

from app.audiodrama.alignment import words_from_characters
from app.audiodrama.models import Cue, Line
from app.audiodrama.parser import ScriptError, ScriptParser


def parse(text=None):
    return ScriptParser().parse(text if text is not None else FIXTURE.read_text(encoding="utf-8"))


def test_the_cast_table_gives_voices_traits_and_the_narrator():
    script = parse()
    cast = script.characters
    assert list(cast) == ["راوی", "مرد سگ‌گردان", "اپراتور"]
    assert cast["راوی"].is_narrator and cast["راوی"].voice_id == "rexsZJO2OhnY5Ihuqj89" and cast["راوی"].voice_name == "Mohsen"
    assert not cast["اپراتور"].is_narrator and cast["اپراتور"].voice_id == "21m00Tcm4TlvDq8ikWAM"
    assert cast["مرد سگ‌گردان"].profile == {"interruption_tendency": 0.2, "impulsiveness": 0.3}
    assert "interruption_tendency" not in cast["مرد سگ‌گردان"].description


def test_cues_pauses_and_speeches_come_out_in_order_with_ids():
    items = parse().scenes[0].items
    kinds = [(type(i).__name__, getattr(i, "kind", None) or i.speaker) for i in items]
    assert kinds == [("Cue", "music"), ("Cue", "sfx"), ("Cue", "silence"), ("Line", "راوی"), ("Cue", "silence"), ("Line", "راوی"),
                     ("Line", "مرد سگ‌گردان"), ("Line", "اپراتور"), ("Cue", "silence"), ("Line", "راوی")]
    assert [i.id for i in items if isinstance(i, Line)] == ["L001", "L002", "L003", "L004", "L005"]
    assert [i.id for i in items if isinstance(i, Cue)] == ["C001", "C002", "C003", "C004", "C005"]


def test_a_cue_line_with_a_sound_and_a_pause_is_two_cues():
    sound, pause = parse().scenes[0].items[1:3]
    assert sound.kind == "sfx" and sound.text.startswith("باد") and pause.kind == "silence" and pause.seconds == 1.5


def test_pause_lengths_in_words_half_and_digits():
    items = parse().scenes[0].items
    pauses = [i.seconds for i in items if isinstance(i, Cue) and i.kind == "silence"]
    assert pauses == [1.5, 0.5, 2.0]


def test_a_pause_inside_a_speech_splits_it_into_a_continued_line():
    first, second = (i for i in parse().scenes[0].items if isinstance(i, Line) and i.speaker == "راوی" and i.id in ("L001", "L002"))
    assert first.text == "دوم آوریل. سه‌شنبه صبح." and not first.continues and second.continues and second.tone == first.tone == "آروم، گرم"


def test_a_line_that_ends_with_a_dash_is_unfinished():
    lines = {i.id: i for i in parse().lines()}
    assert lines["L003"].unfinished and lines["L003"].text.endswith("آ—") and not lines["L004"].unfinished


def test_the_end_line_and_notes_are_not_part_of_the_drama():
    assert len(parse().lines()) == 5


def test_a_speaker_who_is_not_in_the_cast_and_a_missing_cast_are_errors():
    with pytest.raises(ScriptError, match="not understood"):
        parse(FIXTURE.read_text(encoding="utf-8").replace("اپراتور  «رسمی»", "غریبه  «رسمی»"))
    with pytest.raises(ScriptError, match="no cast"):
        parse("عنوان\n\n=====\nصحنه ۱ — الف\n=====\n")


def test_a_pause_without_a_length_is_an_error():
    with pytest.raises(ScriptError, match="length of the pause"):
        parse(FIXTURE.read_text(encoding="utf-8").replace("۳.  ⏸  ۲ ثانیه", "۳.  ⏸  مدتی"))


def test_word_times_ignore_marks_without_letters_and_keep_the_words_apart():
    chars = list("ab — cd")
    starts = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6]
    ends = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7]
    words = words_from_characters(chars, starts, ends)
    assert [(w.text, w.start, w.end) for w in words] == [("ab", 0.0, 0.2), ("cd", 0.5, 0.7)]


def test_indented_words_after_a_blank_line_go_on_with_the_same_voice_until_a_cue_or_another_voice():
    text = FIXTURE.read_text(encoding="utf-8").split("پایانِ بخش اول")[0].replace(
        "راوی  «کوتاه»\n  از زیر ورقه یه استخون بیرون زده.", "راوی  «کوتاه»\n  از زیر ورقه یه استخون بیرون زده.\n\n  دومین بند همون حرف.")
    lines = ScriptParser().parse(text).lines()
    assert [l.speaker for l in lines][-2:] == ["راوی", "راوی"] and lines[-1].text == "دومین بند همون حرف."


def test_a_line_written_over_several_rows_is_replaced_through_its_rows_and_the_next_lines_keep_theirs():
    from app.audiodrama.edit import replace_line

    text = "نمایش\nCast\nراوی  Bill pqHfZKP75CvOlQylNhV4 narrator\nزن  Rachel 21m00Tcm4TlvDq8ikWAM a\n=====\nScene 1 — x\n=====\nراوی  «آرام»\n  اول.\n  دوم.\n  ⏸ یک ثانیه\n  سوم.\nزن  «تند»\n  اول. دوم.\n"
    script = ScriptParser().parse(text, "fa")
    first, third, woman = script.lines()
    assert first.text == "اول. دوم." and len(first.rows) == 2 and third.text == "سوم." and woman.text == "اول. دوم."
    once = replace_line(text, script, first.id, "یه چیز دیگه.")
    twice = replace_line(once, script, woman.id, "جواب.")                   # the script parsed before the first change is still right for the next one
    lines = ScriptParser().parse(twice, "fa").lines()
    assert [i.text for i in lines] == ["یه چیز دیگه.", "سوم.", "جواب."]
