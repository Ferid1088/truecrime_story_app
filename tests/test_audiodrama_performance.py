"""The performance of a line: markers in the screenplay, the segments they make, how a marked line is voiced (each segment alone, stretched to its speed, joined) and what the checks say."""

import asyncio

import pytest
from audiodrama_support import FakeVoices, tone, wav_bytes

from app.audiodrama import media
from app.audiodrama.models import Character
from app.audiodrama.parser import ScriptError, ScriptParser
from app.audiodrama.performance import PerformanceError, markup_text, parse_markup, resolve
from app.audiodrama.settings import AudioDramaConfig
from app.audiodrama.studio import NonverbalLibrary, TakeStudio
from app.core.ai_config import ai_config

CFG = ai_config.audiodrama_settings()
BILL = CFG.narrator_voice_id
FA = CFG.pool("fa")


def screenplay(body: str, header: str = "زن  «مردد»", scene_extra: str = "") -> str:
    return f"نمایش\nCast\nراوی  Bill {BILL} narrator\nزن  {FA[0].name} {FA[0].id} a woman\n=====\nScene 1 — x\n=====\n{scene_extra}{header}\n  {body}\n"


def test_markers_make_segments_with_the_deliverys_numbers_and_the_text_keeps_only_the_words():
    text, segments = parse_markup("<unsure>ام... فکر می‌کنم <sigh> <sure speed=1.2>مال آدمه.", CFG)
    assert text == "ام... فکر می‌کنم مال آدمه."
    assert [(s.kind, s.delivery) for s in segments] == [("speech", "unsure"), ("sound", "sigh"), ("speech", "sure")]
    parts = resolve(ScriptParser().parse(screenplay("<unsure>ام... فکر می‌کنم <sigh> <sure speed=1.2>مال آدمه."), "fa").lines()[0], CFG)
    assert parts[0].speed == CFG.performance.deliveries["unsure"].speed < 1.0 < parts[2].speed == 1.2
    assert parts[0].gap_before_s == 0.0 and parts[2].gap_before_s == CFG.performance.deliveries["sure"].gap_before_s


def test_the_markers_are_written_back_as_they_were_read():
    line = ScriptParser().parse(screenplay("<unsure>ام... فکر می‌کنم <laugh> <sure speed=1.2>مال آدمه."), "fa").lines()[0]
    assert markup_text(line.segments) == line.marked == "<unsure>ام... فکر می‌کنم <laugh> <sure speed=1.2>مال آدمه."


@pytest.mark.parametrize("body, message", [("<mumbling>ام", "neither a delivery nor a nonverbal"), ("<sure speed=2.5>ام", "outside"), ("<sure volume=1>ام", "unknown settings"),
                                           ("<sigh>", "needs words"), ("<unsure>a <sure>b <unsure>c <sure>d <unsure>e <sure>f", "segments")])
def test_a_marker_the_config_does_not_know_or_a_number_outside_its_limits_is_refused(body, message):
    with pytest.raises(PerformanceError, match=message):
        parse_markup(body, CFG)
    with pytest.raises(ScriptError, match=message):
        ScriptParser().parse(screenplay(body), "fa")


def test_the_header_names_a_perspective_and_the_scene_a_space_and_both_must_be_in_the_config():
    script = ScriptParser().parse(screenplay("سلام.", "زن  «مردد» @door", "(space: kitchen)\n"), "fa")
    assert script.lines()[0].perspective == "door" and script.scenes[0].space == "kitchen"
    with pytest.raises(ScriptError, match="perspective"):
        ScriptParser().parse(screenplay("سلام.", "زن @underwater"), "fa")
    with pytest.raises(ScriptError, match="space"):
        ScriptParser().parse(screenplay("سلام.", scene_extra="(space: moon)\n"), "fa")


def test_every_delivery_is_inside_the_speed_limits_and_a_delivery_outside_them_is_refused_at_load():
    from pydantic import ValidationError

    data = CFG.model_dump(by_alias=True)
    data["performance"]["deliveries"]["sure"]["speed"] = 2.0
    with pytest.raises(ValidationError, match="speed"):
        AudioDramaConfig(**data)
    assert all(CFG.performance.speed_min <= d.speed <= CFG.performance.speed_max for d in CFG.performance.deliveries.values())


class LibrarySounds:
    def __init__(self):
        self.prompts = []

    async def generate(self, prompt, seconds, loop, influence, model_id=None):
        self.prompts.append(prompt)
        return wav_bytes(tone(seconds, 0.2, 400.0)), None


def studio(tmp_path, voices):
    return TakeStudio(tmp_path, voices, CFG, NonverbalLibrary(tmp_path, LibrarySounds(), CFG))


def test_a_marked_line_is_voiced_segment_by_segment_stretched_joined_and_its_word_times_follow(tmp_path):
    voices = FakeVoices(per_word=0.4, lead=0.2)
    line = ScriptParser().parse(screenplay("<unsure>ام فکر می‌کنم <sure speed=1.25>مال آدمه."), "fa").lines()[0]
    character = Character(key="زن", voice_id=FA[0].id, gender="female")
    take = asyncio.run(studio(tmp_path, voices).take(character, line, "fa"))
    assert len(voices.requests) == 2 and voices.requests[0].settings["stability"] == CFG.performance.deliveries["unsure"].stability
    assert voices.requests[0].next_text == "مال آدمه." and voices.requests[1].previous_text == "ام فکر می‌کنم"
    assert [w.text for w in take.words] == ["ام", "فکر", "می‌کنم", "مال", "آدمه."]
    sure_speed = 1.25
    first, second = take.words[0], take.words[3]
    assert first.end - first.start > 0.4 / 2 / sure_speed          # the slow segment is stretched longer than its source
    assert take.words[-1].end > second.start > first.end
    sure_words = take.words[3:]
    assert sure_words[-1].end - sure_words[0].start == pytest.approx(0.8 / sure_speed, abs=0.1)
    heard = media.decode(take.path, CFG.mix.sample_rate)
    assert len(heard) / CFG.mix.sample_rate == pytest.approx(take.duration, abs=0.1)


def test_the_gap_before_a_segment_is_the_deliverys_and_a_slower_delivery_takes_longer(tmp_path):
    voices = FakeVoices(per_word=0.4, lead=0.2)
    character = Character(key="زن", voice_id=FA[0].id, gender="female")
    slow = ScriptParser().parse(screenplay("<neutral>یک دو <grief>سه چهار"), "fa").lines()[0]
    fast = ScriptParser().parse(screenplay("<neutral>یک دو <pressed>سه چهار"), "fa").lines()[0]
    a = asyncio.run(studio(tmp_path, voices).take(character, slow, "fa"))
    b = asyncio.run(studio(tmp_path, voices).take(character, fast, "fa"))
    gap_a, gap_b = a.words[2].start - a.words[1].end, b.words[2].start - b.words[1].end
    assert gap_a > gap_b > 0 and a.duration > b.duration + 0.5


def test_a_sound_is_made_once_per_gender_placed_between_the_words_and_is_no_word(tmp_path):
    voices, sounds = FakeVoices(per_word=0.4, lead=0.2), LibrarySounds()
    st = TakeStudio(tmp_path, voices, CFG, NonverbalLibrary(tmp_path, sounds, CFG))
    line = ScriptParser().parse(screenplay("<neutral>یک دو <sigh> سه چهار"), "fa").lines()[0]
    character = Character(key="زن", voice_id=FA[0].id, gender="female")
    take = asyncio.run(st.take(character, line, "fa"))
    assert sounds.prompts == [CFG.performance.nonverbal["sigh"].prompt["female"]] and [w.text for w in take.words] == ["یک", "دو", "سه", "چهار"]
    assert take.words[2].start - take.words[1].end > CFG.performance.nonverbal["sigh"].trim_s * 0.5
    asyncio.run(st.take(character, line, "fa"))
    assert len(sounds.prompts) == 1 and len(voices.requests) == 2          # the second call is all from the files


def test_a_plain_line_is_one_request_with_the_words_as_they_are(tmp_path):
    voices = FakeVoices()
    line = ScriptParser().parse(screenplay("سلام، من اینجام.", "زن  «آرام»"), "fa").lines()[0]
    take = asyncio.run(studio(tmp_path, voices).take(Character(key="زن", voice_id=FA[0].id), line, "fa"))
    assert [r.text for r in voices.requests] == ["سلام، من اینجام."] and len(take.words) == 3


def test_a_changed_delivery_in_the_config_makes_a_new_take_name():
    st = TakeStudio.__new__(TakeStudio)
    st.cfg = CFG
    line = ScriptParser().parse(screenplay("<unsure>ام"), "fa").lines()[0]
    character = Character(key="زن", voice_id=FA[0].id, gender="female")
    first = TakeStudio.key_of(st.request(character, line, 0, "fa"), "fa")
    data = CFG.model_dump(by_alias=True)
    data["performance"]["deliveries"]["unsure"]["speed"] = 0.8
    st.cfg = AudioDramaConfig(**data)
    assert TakeStudio.key_of(st.request(character, line, 0, "fa"), "fa") != first
