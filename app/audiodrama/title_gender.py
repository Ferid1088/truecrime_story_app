"""The gender of a person's title (owner order 2026-12-10): the title that names a speaker on screen and in the role names agrees with the speaker's gender in every language that inflects professions or articles
("Rechtsmedizinerin", "la médica legista", "Passantin"). The gender comes from the cast data (`perspective.roles[...].gender`); the forms are the language's table `gendered_titles` / `leading_articles` in
config `film_perspective.speaker_labels.languages` (a language with no grammatical gender in titles has an empty table and is left as it is)."""

from __future__ import annotations

import re

GENDERS = ("male", "female")


class TitleGender:
    """Makes a title agree with a speaker's gender and finds the words of a title that contradict it."""

    def __init__(self, words):
        self.words = words
        self.pairs = {g: {p.male.lower() if g == "male" else p.female.lower(): (p.male, p.female) for p in words.gendered_titles if p.male != p.female} for g in GENDERS}

    def _pattern(self, forms: list[str]) -> re.Pattern | None:
        if not forms:
            return None
        front = "|".join(map(re.escape, self.words.proclitics))
        return re.compile(rf"(?<![\w])((?:{front})?)({'|'.join(re.escape(f) for f in sorted(forms, key=len, reverse=True))})(?![\w])" if front else
                          rf"(?<![\w])()({'|'.join(re.escape(f) for f in sorted(forms, key=len, reverse=True))})(?![\w])", re.IGNORECASE)

    def agree(self, text: str, gender: str) -> str:
        """`text` with every title word of the other gender replaced by its form of `gender` (a person of no known gender keeps the configured form)."""
        if gender not in GENDERS:
            return text
        other = "female" if gender == "male" else "male"
        pattern = self._pattern(list(self.pairs[other]))
        if pattern is None:
            return text

        def swap(m: re.Match) -> str:
            pair = self.pairs[other][m.group(2).lower()]
            new = pair[0] if gender == "male" else pair[1]
            return m.group(1) + (new[:1].upper() if m.group(2)[:1].isupper() else new[:1].lower()) + new[1:]          # the capital of the matched word is kept

        return pattern.sub(swap, text)

    def conflicts(self, title: str, gender: str) -> list[str]:
        """The words of `title` (its title words and its leading article) that belong to the other gender than `gender`."""
        if gender not in GENDERS:
            return []
        other = "female" if gender == "male" else "male"
        pattern = self._pattern(list(self.pairs[other]))
        found = [m.group(0) for m in pattern.finditer(title)] if pattern else []
        first = re.match(r"[^\W\d_]+", title.strip().lower())
        articles = self.words.leading_articles
        if first and first.group(0) in articles.get(other, []) and first.group(0) not in articles.get(gender, []):
            found.insert(0, first.group(0))
        return found
