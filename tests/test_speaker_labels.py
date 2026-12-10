"""The label of a person who speaks: official title first, the name only when allowed, no withheld name before its act, a descriptor for shared titles, the card's window left free."""

from __future__ import annotations

import pytest

from app.core.ai_config import ai_config
from app.documentary import film_integrity as FI
from app.documentary.speaker_labels import Labeller, LabelMissing, overlays_from

ENTRIES = [{"name": "Sarah Mayhew", "role": "victim", "reveal": 2, "tokens": {"sarah", "mayhew"}}, {"name": "Steven Sansom", "role": "culprit", "reveal": 6, "tokens": {"steven", "sansom"}}]
PEOPLE = {
    "her mother": {"filler_class": "family", "standing": "family"},
    "her father": {"filler_class": "family", "standing": "family"},
    "the man with the dog": {"filler_class": "witness", "standing": "finder"},
    "Detective Inspector Martin Thorpe": {"filler_class": "officer", "standing": "investigator"},
    "the detective tracing her last movements": {"filler_class": "officer", "standing": "investigator"},
    "the detective who read the messages": {"filler_class": "officer", "standing": "investigator"},
    "the officer who examined Sarah's flat": {"filler_class": "officer", "standing": "investigator"},
    "the officer who arrested Sansom": {"filler_class": "officer", "standing": "investigator"},
    "the judge": {"filler_class": "judge", "standing": "judge"},
    "the prosecutor": {"filler_class": "judge", "standing": "prosecutor"},
    "the pathologist who examined her body": {"filler_class": "pathologist", "standing": "specialist"},
}


def labels(act: int) -> dict[str, str]:
    return Labeller("en", ENTRIES, PEOPLE).titles(sorted(PEOPLE), act)


def test_a_relative_is_the_victims_until_the_story_names_the_victim_and_the_finder_gets_a_short_description():
    before, after = labels(1), labels(2)
    assert before["her mother"] == "Victim's mother" and before["her father"] == "Victim's father"
    assert after["her mother"] == "Sarah's mother" and after["her father"] == "Sarah's father"
    assert before["the man with the dog"] == "Passer-by who found the remains"


def test_the_title_comes_first_then_the_name_without_a_colon_and_a_judge_or_prosecutor_has_only_the_title():
    out = labels(3)
    assert out["Detective Inspector Martin Thorpe"] == "Detective Inspector Martin Thorpe"
    assert out["the judge"] == "Judge" and out["the prosecutor"] == "Prosecutor" and out["the pathologist who examined her body"] == "Pathologist"
    assert not any(":" in text or " - " in text for text in out.values())


def test_people_who_share_a_title_are_told_apart_by_at_most_five_words_of_their_own_data_and_a_withheld_name_never_shows_in_them():
    before, after = labels(1), labels(6)
    assert before["the detective tracing her last movements"] == "Detective, tracing her last movements"
    assert before["the detective who read the messages"] == "Detective, who read the messages"
    assert all(len(t.split(", ", 1)[1].split()) <= 5 for t in before.values() if ", " in t)
    assert before["the officer who examined Sarah's flat"] == "Police officer, who examined the victim's flat"          # the victim is not named yet
    assert before["the officer who arrested Sansom"] == "Police officer, who arrested the suspect"
    assert after["the officer who examined Sarah's flat"] == "Police officer, who examined Sarah's flat" and after["the officer who arrested Sansom"] == "Police officer, who arrested Sansom"


def test_the_gate_fails_a_label_that_says_a_withheld_name_and_every_person_has_a_label():
    out = labels(1)
    assert all(out[role] for role in PEOPLE)
    names = {t: e["reveal"] for e in ENTRIES for t in e["tokens"]}
    assert not any(FI.text_issues(text, 1, names) for text in out.values())
    labeller = Labeller("en", ENTRIES, PEOPLE)
    with pytest.raises(FI.PoirotViolation):
        labeller._checked("Sarah's mother", 1)
    with pytest.raises(LabelMissing, match="no speaker label words"):
        Labeller("xx", ENTRIES, PEOPLE)


def test_one_label_for_the_turns_of_a_person_a_lead_and_a_tail_no_overlap_with_the_next_person_and_the_cards_window_free():
    turns = [(10.0, 20.0, "Victim's mother", "m"), (20.5, 30.0, "Victim's mother", "m"), (31.0, 40.0, "Judge", "j"), (60.0, 70.0, "Judge", "j")]
    out = overlays_from(turns, [(64.0, 66.0)])
    assert [o["text"] for o in out] == ["Victim's mother", "Judge", "Judge", "Judge"]
    assert out[0]["start"] == pytest.approx(9.7) and out[0]["end"] == pytest.approx(30.4)          # one label over both turns, the lead before and the tail after
    assert out[1]["start"] == pytest.approx(30.7) and out[1]["end"] == pytest.approx(40.4)
    assert [(o["start"], o["end"]) for o in out[2:]] == [(pytest.approx(59.7), pytest.approx(64.0)), (pytest.approx(66.0), pytest.approx(70.4))]          # the subscribe card's window is left free


def test_every_configured_language_has_the_words_of_a_label_and_the_overlay_kind_is_drawn_on_the_left_a_quarter_of_the_height_above_the_bottom():
    from app.documentary.visuals.typography import overlay

    for language, words in ai_config.audiodrama_settings().film_perspective.speaker_labels.languages.items():
        assert words.kinds and words.plain and words.relation_words and words.owner_unknown, language
    layer = overlay("speaker", "Victim's mother", "en", 1920, 1080)
    box = layer.getbbox()
    assert box is not None and box[0] < 1920 * 0.25 and abs(box[3] - 1080 * 0.75) < 20          # left side, the lower edge of the plate at a quarter of the height above the bottom


NATIVE = {
    "de": {"mother": "ihre Mutter", "judge": "die Richterin", "detective": "der Kommissar, der die Nachrichten las", "finder": "der Mann mit dem Hund"},
    "ar": {"mother": "والدتها", "judge": "القاضية", "detective": "المحقق الذي قرأ الرسائل", "finder": "الرجل صاحب الكلب"},
    "es": {"mother": "su madre", "judge": "la jueza", "detective": "el inspector que leyó los mensajes", "finder": "el hombre del perro"},
    "it": {"mother": "sua madre", "judge": "la giudice", "detective": "l'investigatore che lesse i messaggi", "finder": "l'uomo con il cane"},
    "fr": {"mother": "sa mère", "judge": "la juge", "detective": "l'enquêteur qui a lu les messages", "finder": "l'homme au chien"},
    "pt": {"mother": "a mãe dela", "judge": "a juíza", "detective": "o detetive que leu as mensagens", "finder": "o homem do cão"},
    "tr": {"mother": "annesi", "judge": "hâkim", "detective": "mesajları okuyan dedektif", "finder": "köpekli adam"},
}
VICTIM_NAME = {"de": "Sarah", "ar": "سارة", "es": "Sarah", "it": "Sarah", "fr": "Sarah", "pt": "Sarah", "tr": "Sarah"}


@pytest.mark.parametrize("language", sorted(NATIVE))
def test_every_language_labels_its_people_in_its_own_words_with_the_victims_word_until_she_is_named_and_the_judge_by_title_and_name(language):
    rows = NATIVE[language]
    people = {rows["mother"]: {"filler_class": "family", "standing": "family", "gender": "female"}, rows["judge"]: {"filler_class": "judge", "standing": "judge", "gender": "female", "honorific": "Mrs. Justice Cutts"},
              rows["detective"]: {"filler_class": "officer", "standing": "investigator", "gender": "male"}, rows["finder"]: {"filler_class": "witness", "standing": "finder", "gender": "male"}}
    written = {"Sarah": VICTIM_NAME[language], "Cutts": "Cutts"}
    labeller = Labeller(language, [dict(e, tokens=set(e["tokens"])) for e in ENTRIES], people, written)
    before, after = labeller.titles(sorted(people), 1), labeller.titles(sorted(people), 2)
    words = ai_config.audiodrama_settings().film_perspective.speaker_labels.languages[language]
    victim = words.possessive_unknown.format(relation=words.relation_words["mother"]) if words.possessive_unknown else words.possessive.format(owner=words.owner_unknown, relation=words.relation_words["mother"])
    named = {"de": "Sarahs Mutter", "tr": "Sarah'ın annesi"}.get(language) or words.possessive.format(owner=VICTIM_NAME[language], relation=words.relation_words["mother"])
    assert before[rows["mother"]] == victim and after[rows["mother"]] == named and before[rows["mother"]] != after[rows["mother"]]
    assert before[rows["judge"]] == f"{words.judge_titles['female']} Cutts" and before[rows["finder"]] == words.kinds[0].label
    assert before[rows["detective"]] and ":" not in before[rows["detective"]]
    assert not any("sarah" in text.lower() or VICTIM_NAME[language] in text for text in before.values())          # the victim's name is not in any label before her act, in any script


def test_a_premade_voice_is_cast_only_when_no_native_voice_fits_outside_the_english_film():
    from app.audiodrama.film_voices import cast_film

    cfg = ai_config.audiodrama_settings()
    old_woman = {"her mother": {"gender": "female", "age": "old", "filler_class": "family", "hesitation": 0.5}}
    for language in ("de", "tr", "ar"):
        voice = cast_film(old_woman, language, cfg).voices["her mother"]
        assert not voice.label_source.startswith("ElevenLabs premade"), language
    assert cast_film(old_woman, "en", cfg).voices["her mother"].name == "Lily"          # the English film keeps its premade cast


def _shared(language: str, roles: list[str], gender: str = "male") -> dict[str, str]:
    people = {r: {"filler_class": "officer", "standing": "investigator", "gender": gender} for r in roles}
    return Labeller(language, [], people).titles(roles, 9)


def test_the_real_spanish_descriptor_is_not_cut_at_the_relative_pronoun():
    out = _shared("es", ["uno de los agentes que registraron el campo donde apareció el cuerpo", "el agente que revisó las grabaciones"])
    assert out["el agente que revisó las grabaciones"] == "Agente de policía, que revisó las grabaciones"
    assert out["uno de los agentes que registraron el campo donde apareció el cuerpo"] == "Agente de policía"          # "uno de los agentes" only says the title again
    assert not any(t.endswith((" que", " de", " los")) for t in out.values())


def test_the_real_french_descriptor_is_not_cut_after_a_relative_verb_and_an_article():
    out = _shared("fr", ["l'inspecteur qui a étudié les dossiers de la victime", "l'inspectrice qui a lu les messages de la famille"])
    assert all(t.split(", ", 1)[1].split()[-1] not in {"les", "qui", "a", "la", "de"} for t in out.values())


SHORT = {**{k: v["detective"] for k, v in NATIVE.items()}, "en": "the officer who read the messages"}
LONG = {
    "en": "the officer who searched the flat where the body lay",
    "de": "der Beamte, der die Wohnung durchsuchte und die Zeugen befragte",
    "es": "el agente que registró el piso donde estaba el cuerpo",
    "it": "l'agente che ha esaminato le prove nell'appartamento della vittima",
    "fr": "l'enquêteur qui a étudié les dossiers de la victime",
    "pt": "o agente que revistou o apartamento onde estava o corpo",
    "tr": "evde arama yapan ve tanıkları sorgulayan polis",
    "ar": "الضابط الذي فتش الشقة التي وجدت فيها الجثة",
}


@pytest.mark.parametrize("language", sorted(LONG))
def test_a_long_role_gives_a_complete_descriptor_in_every_language_that_never_ends_on_a_function_word(language):
    out = _shared(language, [LONG[language], SHORT[language]])
    words = ai_config.audiodrama_settings().film_perspective.speaker_labels.languages[language]
    dangling = {w.lower() for w in [*words.dangling_words, *words.clause_starts]}
    for label in out.values():
        last = label.rsplit(" ", 1)[-1].lower().strip(",.")
        assert last not in dangling and not label.endswith(("'", "’")), label
    assert len(set(out.values())) == 2


def test_the_english_descriptor_ends_before_where():
    assert _shared("en", ["the officer who searched the flat where the body lay", "the officer who read the messages"])["the officer who searched the flat where the body lay"] == "Police officer, who searched the flat"


def test_nothing_complete_left_is_a_title_only_label_and_two_people_with_one_label_are_refused_loudly():
    assert _shared("en", ["the officer who"]) == {"the officer who": "Police officer"}
    with pytest.raises(LabelMissing, match="share one speaker label"):
        _shared("en", ["the officer who", "an officer that"])


def test_a_descriptor_that_is_the_same_when_short_is_told_apart_by_the_longer_complete_one():
    out = _shared("en", ["the officer who searched the old flat on Mill Road", "the officer who searched the old flat on Station Road"])
    assert len(set(out.values())) == 2 and all(t.split(", ", 1)[1].split()[-1] not in {"the", "on"} for t in out.values())


def _relative(language: str, victim: str, written: dict[str, str]) -> str:
    entries = [{"name": f"{victim} Mayhew", "role": "victim", "reveal": 2, "tokens": {victim.lower(), "mayhew"}}]
    mother = NATIVE[language]["mother"]
    return Labeller(language, entries, {mother: {"filler_class": "family", "standing": "family", "gender": "female"}}, written).label(mother, 3)


def test_the_german_genitive_is_put_on_once_even_when_the_adaptation_wrote_the_name_inflected():
    assert _relative("de", "Sarah", {"Sarah": "Sarahs"}) == "Sarahs Mutter"          # the bug: "Sarahss Mutter"
    assert _relative("de", "Sarah", {}) == "Sarahs Mutter"
    assert _relative("de", "Lukas", {}) == "Lukas' Mutter" and _relative("de", "Max", {}) == "Max' Mutter"


def test_the_turkish_genitive_follows_vowel_harmony():
    assert _relative("tr", "Sarah", {}) == "Sarah'ın annesi"
    assert _relative("tr", "Elif", {}) == "Elif'in annesi" and _relative("tr", "Zeynep", {}) == "Zeynep'in annesi"
    assert _relative("tr", "Nuri", {}) == "Nuri'nin annesi" and _relative("tr", "Ayşe", {}) == "Ayşe'nin annesi"


@pytest.mark.parametrize("language,expected", [("es", "Madre de Sarah"), ("it", "Madre di Sarah"), ("fr", "Mère de Sarah"), ("pt", "Mãe de Sarah"), ("ar", "والدة سارة")])
def test_the_other_languages_keep_their_possessive(language, expected):
    assert _relative(language, "Sarah", {"Sarah": VICTIM_NAME[language]}) == expected


LIVE_CLAUSES = [
    ("de", ["die Kommissarin, die die Nachrichten las", "die Kommissarin, die ihre letzten Wege nachvollzog"], ["Kommissarin, die Nachrichten las", "Kommissarin, die ihre letzten Wege nachvollzog"], "female"),
    ("it", ["la poliziotta che ha cercato nell'appartamento", "un agente che ha cercato nel campo"], ["Agente di polizia, che ha cercato nell'appartamento", "Agente di polizia, che ha cercato nel campo"], "female"),
    ("it", ["l'ispettrice che ricostruiva i suoi ultimi spostamenti", "l'investigatrice che ha letto i messaggi"], ["Investigatrice, che ricostruiva", "Investigatrice, che ha letto i messaggi"], "female"),
    ("fr", ["l'inspectrice qui a lu les messages", "l'inspectrice qui cherche à retracer ses derniers déplacements"], ["Enquêtrice, qui a lu les messages", "Enquêtrice, qui cherche à retracer"], "female"),
    ("pt", ["a detetive que leu as mensagens", "a detetive que investigava os últimos passos dela"], ["Detetive, que leu as mensagens", "Detetive, que investigava os últimos passos"], "female"),
    ("ar", ["المحققة التي قرأت الرسائل", "المحققة التي تتبعت آخر تحركات المرأة"], ["محققة, التي قرأت الرسائل", "محققة, التي تتبعت آخر تحركات المرأة"], "female"),
]


@pytest.mark.parametrize("language,roles,expected,gender", LIVE_CLAUSES)
def test_a_descriptor_that_is_a_relative_clause_keeps_its_relative_pronoun_in_every_language(language, roles, expected, gender):
    out = _shared(language, roles, gender)
    assert [out[r] for r in roles] == expected


def test_an_italian_name_after_an_elided_article_is_the_persons_name_and_the_label_is_title_and_name_only():
    out = _shared("it", ["l'ispettore Martin Thorpe", "l'investigatore che ha esaminato le riprese", "l'investigatore"])
    assert out["l'ispettore Martin Thorpe"] == "Investigatore Martin Thorpe"
    assert all(" l'" not in label and not label.startswith("Investigatore, l") for label in out.values())


def test_a_descriptor_that_only_restates_the_title_is_dropped_when_two_people_are_told_apart_by_something_else():
    out = _shared("it", ["l'ispettrice", "l'investigatrice che ha letto i messaggi"], "female")
    assert out["l'ispettrice"] == "Investigatrice"          # the bug: "Investigatrice, l'ispettrice"
    assert out["l'investigatrice che ha letto i messaggi"] == "Investigatrice, che ha letto i messaggi"
    with pytest.raises(LabelMissing, match="share one speaker label"):
        _shared("it", ["l'investigatrice", "l'ispettrice"], "female")          # two people the data cannot tell apart are still refused


def test_every_language_that_has_relative_pronouns_lists_them_and_the_elisions_are_italian_and_french_only():
    languages = ai_config.audiodrama_settings().film_perspective.speaker_labels.languages
    assert {l for l, w in languages.items() if w.elisions} == {"it", "fr"}
    assert all(languages[l].relative_pronouns for l in ("en", "de", "es", "it", "fr", "pt", "ar"))
