"""The dialogue checks against a card: each rule has a text that breaks it and a text that passes."""

from audiodrama_plan_support import CFG, POOL, good_cards, good_cast, good_source, parsed

from app.audiodrama.cards import cards_from_list
from app.audiodrama.casting import CastingAllocator
from app.audiodrama.dialogue import ScreenplayBuilder
from app.audiodrama.dialogue_qa import DialogueChecker
from app.audiodrama.parser import ScriptParser

CAST, CARDS = parsed()
CASTING = CastingAllocator(CFG).allocate(CAST, CARDS, POOL)
BUILDER = ScreenplayBuilder(CFG, "fa", CAST, CASTING)
CHECKER = DialogueChecker(CFG, "fa")


def speech(role, text):
    return f"{role}  «x»\n  {text}\n"


def scene_of(body, card=None, cast=None):
    card = card or CARDS[0]
    script = ScriptParser(CFG).parse(BUILDER.build("x", [card], [body]), "fa")
    return CHECKER.scene(script.scenes[0], script, card, cast or CAST)


GOOD = speech("officer", "detective, welcome to the desk, one two three.") + speech("detective", "officer, tell me, one and two.") + speech("officer", "yes detective.")


def test_a_good_scene_has_no_hard_finding():
    assert scene_of(GOOD).hard == []


def test_the_place_must_be_spoken_by_a_person_in_the_first_three_lines():
    body = speech("officer", "detective, hello, one two three.") + speech("detective", "officer, hi.") + speech("officer", "so.") + speech("detective", "the desk.")
    assert any("place words" in p for p in scene_of(body).hard)


def test_the_narrator_may_not_say_where_we_are():
    body = speech("راوی", "We are in the desk.") + GOOD
    assert any("narrator says where we are" in p for p in scene_of(body).hard)


def test_a_first_appearance_without_an_introducing_word_fails():
    body = speech("officer", "welcome to the desk, one two three.") + speech("detective", "hello, one and two.") + speech("officer", "yes.")
    found = scene_of(body).hard
    assert any("detective appears for the first time without being introduced" in p for p in found)


def test_names_between_people_are_counted_in_a_scene_of_a_hundred_words():
    long = speech("officer", " ".join(["word"] * 110) + ", detective.") + speech("detective", "one two three.")
    assert any("names or titles said between people" in p for p in scene_of(long).hard)
    assert not any("names or titles said" in p for p in scene_of(GOOD).hard)


def test_the_talkative_person_is_shown_by_share_cutoffs_and_long_turns():
    card = good_cards()[0]
    card["trait_demo"] = {"role": "officer", "trait": "talkative", "description": "talks ten sentences", "share_target": 0.6}
    card = cards_from_list([card], CFG)[0]
    long = "one two three " + " ".join(["words"] * 30) + "."
    weak = speech("officer", "detective, welcome to the desk, one two three.") + speech("detective", "officer, " + " ".join(["says"] * 30) + ", one and two.") + speech("officer", "yes detective.")
    assert any("of the words" in p for p in scene_of(weak, card).hard)
    strong = (speech("officer", "detective, welcome to the desk, " + long) + speech("detective", "officer, wait—") + speech("officer", long) + speech("detective", "I only—") + speech("officer", long + " detective."))
    found = scene_of(strong, card).hard
    assert not any("of the words" in p or "cuts the others off" in p or "median turn" in p for p in found), found
    no_cut = strong.replace("—", ".")
    assert any("cuts the others off" in p for p in scene_of(no_cut, card).hard)


def test_two_lines_in_a_row_that_start_with_a_filler_fail():
    body = speech("officer", "ام... detective, welcome to the desk, one two three.") + speech("detective", "ام... officer, one two.")
    assert any("start with a filler" in p for p in scene_of(body).hard)


def test_a_judge_addressed_with_the_other_genders_title_fails():
    cast = good_cast()
    cast["roles"][0].update(function="judge", gender="female")
    card = good_cards()[0]
    cast_p, cards_p = parsed(cast, [card])
    body = speech("officer", "detective, welcome to the desk, one two three. جناب قاضی") + speech("detective", "officer, one two.")
    assert any("form 'جناب قاضی' is wrong" in p for p in scene_of(body, cards_p[0], cast_p).hard)
    ok = body.replace("جناب قاضی", "خانم قاضی")
    assert not any("is wrong" in p for p in scene_of(ok, cards_p[0], cast_p).hard)


def test_iranian_procedure_words_in_a_court_scene_and_bookish_words_fail():
    card = good_cards()[0]
    card["function"], card["movements"] = "court", ["a", "b", "c"]
    court = cards_from_list([card], CFG)[0]
    body = GOOD + speech("detective", "the کیفرخواست is read.")
    assert any("procedure of another country" in p for p in scene_of(body, court).hard)
    assert any("bookish word" in p for p in scene_of(GOOD + speech("detective", "لذا بنابراین.")).hard)


def test_digits_and_a_speaker_outside_the_card_fail():
    assert any("digits" in p for p in scene_of(GOOD + speech("detective", "it is 5.")).hard)
    assert any("not in the card" in p for p in scene_of(GOOD + speech("clerk", "hello.")).hard)


def test_an_anchor_whose_keywords_are_not_spoken_is_a_warning_never_a_required_wording():
    body = speech("officer", "detective, welcome to the desk.") + speech("detective", "officer, hello.")
    found = scene_of(body)
    assert any("is not played" in p for p in found.warn) and not any("is not played" in p for p in found.hard)


def test_repeated_fact_across_scenes_fails():
    first, second = CARDS[0], CARDS[1]
    script0 = ScriptParser(CFG).parse(BUILDER.build("x", [first], [GOOD]), "fa")
    again = speech("mother", "one two three, again.")
    script1 = ScriptParser(CFG).parse(BUILDER.build("x", [second], [again]), "fa")
    lines = lambda s: [i for i in s.lines()]     # noqa: E731
    found = CHECKER.drama([(first, lines(script0), []), (second, lines(script1), [])], good_source(), CAST)
    assert any("says again what act1-1 played" in p for p in found)
    narrator = ScriptParser(CFG).parse(BUILDER.build("x", [second], [speech("راوی", "one two three.")]), "fa")
    found = CHECKER.drama([(first, lines(script0), []), (second, [], [i for i in narrator.lines()])], good_source(), CAST)
    assert any("told once" in p for p in found)
    callback = good_cards()
    callback[1]["anchors"][0]["refs"] = good_cards()[0]["anchors"][0]["refs"]
    assert CHECKER.drama([(first, lines(script0), [])], good_source(), CAST) == []


def test_the_narrators_share_of_the_words_and_withheld_names_are_checked_across_the_drama():
    first = CARDS[0]
    script = ScriptParser(CFG).parse(BUILDER.build("x", [first], [speech("راوی", " ".join(["word"] * 50) + ".") + speech("officer", "short.")]), "fa")
    narrator = [i for i in script.lines() if script.characters[i.speaker].is_narrator]
    spoken = [i for i in script.lines() if not script.characters[i.speaker].is_narrator]
    assert any("narrator has" in p for p in CHECKER.drama([(first, spoken, narrator)], good_source(), CAST))
    leak = ScriptParser(CFG).parse(BUILDER.build("x", [first], [speech("officer", "Zed Quill was here.")]), "fa")
    assert any("Zed Quill" in p for p in CHECKER.drama([(first, [i for i in leak.lines() if i.speaker == "officer"], [])], good_source(), CAST))


def test_a_withheld_name_in_the_drama_languages_spelling_is_found_across_the_drama():
    first = CARDS[0]
    leak = ScriptParser(CFG).parse(BUILDER.build("x", [first], [speech("officer", "then zedquill came.")]), "fa")
    spoken = [i for i in leak.lines() if i.speaker == "officer"]
    assert any("Zed Quill" in p for p in CHECKER.drama([(first, spoken, [])], good_source(), CAST))


def test_a_terse_trait_demo_is_not_measured_as_a_talkative_one():
    card = good_cards()[0]
    card["trait_demo"] = {"role": "officer", "trait": "short answers", "description": "answers in a few words", "share_target": 0.3}
    card = cards_from_list([card], CFG)[0]
    assert not any("of the words" in p or "cuts the others off" in p for p in scene_of(GOOD, card).hard)
