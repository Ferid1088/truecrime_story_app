"""Gender agreement of a spoken text (owner order 2026-12-10): a person's gender (`perspective.roles[...].gender`) holds in what the person says about themselves (first-person adjectives, participles and role nouns:
"je suis restée", "estoy cansada", "ich war Zeugin") and in what the narrator says about the person (role noun, article, pronoun). This is the deterministic half of the check: the word tables of config
`film_adaptation.gender_agreement` and the role nouns of `film_perspective.speaker_labels.languages[...].gendered_titles` (the same pairs `TitleGender` uses). What a table cannot know (an article or pronoun in a sentence about a person,
a word that is in no table) is read by the one review call per chunk (`FilmAdaptation._gender_review`)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.audiodrama.title_gender import GENDERS

_STOP = re.compile(r"[.,;:!?…—–()\"«»“”„]")
_WORD = re.compile(r"[\w'’-]+")


@dataclass(frozen=True)
class Wrong:
    """A word of the other gender than the person's, and the form that agrees."""

    word: str
    should_be: str

    def __str__(self) -> str:
        return f"«{self.word}» (write «{self.should_be}»)"


class TextGender:
    """Finds the words of a text that contradict a person's gender in one language."""

    def __init__(self, language: str, cfg):
        self.language = language
        self.rules = cfg.film_adaptation.gender_agreement[language]
        self.window = cfg.film_adaptation.gender_window_words
        self.generic = {w.lower() for w in self.rules.generic_words}
        words = cfg.film_perspective.speaker_labels.languages.get(language)
        self.markers = [m.replace("’", "'").lower() for m in self.rules.markers]
        self.forms: dict[str, dict[str, str]] = {g: {} for g in GENDERS}          # a gender -> the words wrong in that gender's text -> the form that agrees
        self.anywhere: set[str] = set()
        for f in self.rules.forms:
            self._add(f.male, f.female, f.anywhere)
        for pair in (words.gendered_titles if words else []):
            if len(pair.male.split()) == 1 and len(pair.female.split()) == 1:
                self._add(pair.male, pair.female, False)

    def _add(self, male: str, female: str, anywhere: bool) -> None:
        if male.lower() == female.lower() or {male.lower(), female.lower()} & self.generic:
            return
        self.forms["female"][male.lower()] = female          # a woman's text must not hold the male form
        self.forms["male"][female.lower()] = male
        if anywhere:
            self.anywhere |= {male.lower(), female.lower()}

    def first_person(self, text: str, gender: str) -> list[Wrong]:
        """The words in a speaker's own text that have the form of the other gender: after a first-person marker (within `gender_window_words` words, no punctuation between) and, for a form marked `anywhere`, everywhere."""
        if gender not in GENDERS:
            return []
        table, found = self.forms[gender], []
        low = text.replace("’", "'").lower()
        for marker in self.markers:
            for m in re.finditer(rf"(?<![\w']){re.escape(marker)}(?![\w'])", low):
                tail = _STOP.split(low[m.end():], maxsplit=1)[0]
                for word in _WORD.findall(tail)[:self.window]:
                    if word in table:
                        found.append(Wrong(word, table[word]))
        found += [Wrong(w, table[w]) for w in _WORD.findall(low) if w in table and w in self.anywhere]
        return list(dict.fromkeys(found))

    def about_person(self, text: str, title: str, gender: str) -> list[Wrong]:
        """The words of `text` that name the person's own profession or role (a word of the person's `title`, whichever form the title has) in the form of the other gender: the narrator introducing a woman as «der Polizist»."""
        if gender not in GENDERS:
            return []
        low_title, low_text, found = title.replace("’", "'").lower(), text.replace("’", "'").lower(), []
        for word, right in self.forms[gender].items():
            if (re.search(rf"(?<![\w']){re.escape(right.lower())}(?![\w'])", low_title) or re.search(rf"(?<![\w']){re.escape(word)}(?![\w'])", low_title)) and re.search(rf"(?<![\w']){re.escape(word)}(?![\w'])", low_text) and (gender != "female" or self._singular_use(low_text, word)):
                found.append(Wrong(word, right))
        return found

    def _singular_use(self, low_text: str, word: str) -> bool:
        """Whether the masculine `word` stands in the text as the name of one person: not after a word that makes it a plural group («die Arbeiter», «viele Arbeiter»), where the masculine form is the plural of both genders."""
        for m in re.finditer(rf"(?<![\w']){re.escape(word)}(?![\w'])", low_text):
            before = _WORD.findall(low_text[:m.start()])[-1:]
            if not before or before[0] not in self.rules.plural_markers:
                return True
        return False

    def nouns_of(self, title: str) -> set[str]:
        """The role nouns of a title, each by its masculine form (an audit uses it to tell a noun that only one gender holds in a film from one that men and women both hold)."""
        low = title.replace("’", "'").lower()
        return {m for m, f in self.forms["female"].items() if re.search(rf"(?<![\w'])(?:{re.escape(m)}|{re.escape(f.lower())})(?![\w'])", low)}
