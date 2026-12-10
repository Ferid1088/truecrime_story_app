"""The read-only gender audit of a spoken version (any language): every place where a word contradicts the gender of the person it speaks as or about, found with the word tables of `TextGender` (config
`film_adaptation.gender_agreement` and the role nouns of `speaker_labels`). The adaptation's check and the targeted repair (`gender_repair.py`) use the same finder, so a place listed here is what a new adaptation
would refuse. What a table cannot know (an article or pronoun in a sentence about a person, a word that is in no table) is not found here: the model review of `FilmAdaptation._gender_review` reads it."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass

from app.agents.story import _paragraphs, stored_sections
from app.audiodrama.text_gender import TextGender
from app.audiodrama.title_gender import TitleGender
from app.db.models import StoryVersion


@dataclass(frozen=True)
class Flag:
    beat: str
    paragraph: int
    role: str                # the person: for a first-person form the speaker, for a role noun the person whose title holds the noun
    gender: str
    word: str
    should_be: str
    kind: str                # "first_person" | "role_noun"

    def as_dict(self) -> dict:
        return asdict(self)


class GenderAudit:
    def __init__(self, version: StoryVersion, cfg):
        self.version, self.cfg = version, cfg
        self.meta = json.loads(version.narrative_structure)["perspective"]
        self.checker = TextGender(version.language, cfg)
        self.paragraphs = {s["id"]: _paragraphs(s["text"]) for s in stored_sections(version)}

    def flags(self) -> list[Flag]:
        found: list[Flag] = []
        for beat, turns in self.meta["paragraphs"].items():
            for number, role in turns.items():
                gender = self._gender(role)
                found += [Flag(beat, int(number), role, gender, w.word, w.should_be, "first_person") for w in self.checker.first_person(self.paragraphs[beat][int(number) - 1], gender)]
        holders: dict[str, set[str]] = {}
        for role in self.meta["roles"]:
            for noun in self.checker.nouns_of(role):
                holders.setdefault(noun, set()).add(self._gender(role))
        for role in self.meta["roles"]:
            gender, nouns = self._gender(role), self.checker.nouns_of(role)
            for beat, rows in self.paragraphs.items():
                for n, text in enumerate(rows, 1):
                    for w in self.checker.about_person(text, role, gender):
                        noun = next(m for m in nouns if w.word in (m, self.checker.forms["female"][m].lower()))
                        flag = Flag(beat, n, role, gender, w.word, w.should_be, "role_noun")
                        if holders[noun] == {gender} and flag not in found:          # a noun that men and women both hold in this film cannot be pinned on one person
                            found.append(flag)
        return found

    def wrong_titles(self) -> dict[str, list[str]]:
        """The role titles (the names of the people everywhere downstream) whose article or noun has the other gender than the person: title -> the wrong words."""
        words = self.cfg.film_perspective.speaker_labels.languages.get(self.version.language)
        if not words:
            return {}
        return {role: wrong for role in self.meta["roles"] if (wrong := TitleGender(words).conflicts(role, self._gender(role)))}

    def _gender(self, role: str) -> str:
        return str(self.meta["roles"][role].get("gender") or "")

    def paragraphs_to_touch(self) -> list[tuple[str, int]]:
        return sorted({(f.beat, f.paragraph) for f in self.flags()}, key=lambda k: (k[0], k[1]))
