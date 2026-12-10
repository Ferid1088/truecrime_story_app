"""The on-screen label of the person who speaks in a film (owner order 2026-12-09): shown in the middle of the left side while a person other than the narrator speaks, never for the narrator.

What it says comes from the person data the film already has (the role title, the kind of person, the story's withheld names), in the film's language (config `film_perspective.speaker_labels`):
the official title first, then the name when the story names the person and the name is allowed; a relative is "Victim's mother" until the story names the victim (the Poirot rule: the victim's name from its act,
a culprit's never before its own) and "<Name>'s mother" after; the person who found the remains is "Passer-by who found the remains"; people who share a title get a short descriptor of the person's own data
("Detective, tracing her last movements"). The label is checked with the same gate as the spoken text (`film_integrity.text_issues`), and a person who speaks and has no label stops the film."""

from __future__ import annotations

import json
import re

from app.audiodrama.title_gender import TitleGender
from app.core.ai_config import ai_config
from app.documentary import film_integrity as FI
from app.documentary.spoken import _fold

_WORD = re.compile(r"[\w'’-]+")


class LabelMissing(RuntimeError):
    """A person speaks in the film and has no label."""


def _digits(text: object) -> int:
    return int(re.sub(r"\D", "", str(text)) or 0)


def entries_of(db, case) -> list[dict]:
    """The names the story withholds: {name, role (victim|culprit|...), reveal_act (a number), tokens (folded words of three letters or more)}."""
    from app.audiodrama.source import SourceError, case_source

    try:
        withheld = case_source(db, case.id).withheld_names
    except SourceError:
        withheld = []
    return [{"name": str(e.get("name") or ""), "role": str(e.get("role") or ""), "reveal": _digits(e.get("reveal_act")) or 99,
             "tokens": {_fold(w) for w in _WORD.findall(str(e.get("name") or "")) if len(w) >= 3}} for e in withheld if e.get("name")]


class Person:
    """One person of the film as the label reads him or her: the role title, the kind of person, the story's standing."""

    def __init__(self, role: str, spec: dict):
        self.gender = str(spec.get("gender") or "")
        self.role, self.kind, self.standing, self.who = role, str(spec.get("filler_class") or ""), str(spec.get("standing") or ""), str(spec.get("who") or "")
        self.honorific = re.sub(r"\b(Mrs|Mr|Ms|Dr)\.", r"\1", str(spec.get("honorific") or ""))          # "Mrs. Justice Smith" as the source writes it, shown "Mrs Justice Smith"


class Labeller:
    def __init__(self, language: str, entries: list[dict], people: dict[str, dict], written: dict[str, str] | None = None, source_language: str = "en"):
        self.cfg = ai_config.audiodrama_settings().film_perspective.speaker_labels
        if language not in self.cfg.languages:
            raise LabelMissing(f"no speaker label words are configured for {language!r} (config film_perspective.speaker_labels.languages)")
        self.words, self.entries, self.written, self.language, self.source_language = self.cfg.languages[language], entries, written or {}, language, source_language
        for entry in entries:          # the withheld name as the film's language writes it (another script) is withheld too
            entry["tokens"] = {*entry["tokens"], *(_fold(w) for name in entry["name"].split() for w in _WORD.findall(self.written.get(name, "")))}
        self.gender = TitleGender(self.words)
        self.people = {r: Person(r, s) for r, s in people.items()}
        self.victim = next((e for e in entries if e["role"] == "victim"), None)

    # -- the parts of a person -----------------------------------------------------------------------------------------
    def _has(self, key: str, phrase: str) -> bool:
        edge = "" if self.words.affixed else r"(?<![\w])"
        end = "" if self.words.affixed else r"(?![\w])"
        return re.search(rf"{edge}{re.escape(phrase)}{end}", key.lower()) is not None

    def _honorific(self, person: Person) -> str:
        """The form of address of a person the source names ("Mrs Justice Cutts"): as it stands in the source's language, else the language's own word for it before the name (the judge's name is written as the adaptation wrote it)."""
        if self.language == self.source_language:
            return person.honorific
        name = re.sub(r"^(?:Mrs?|Ms|Miss)\s+Justice\s+", "", person.honorific)
        title = getattr(self.words, "judge_titles", {}).get(person.gender, "")
        written = " ".join(self.written.get(w, w) for w in name.split())
        return f"{title} {written}".strip() if title else self.gender.agree(self._kind(person)[0], person.gender)

    def _relation(self, person: Person) -> str | None:
        if person.kind not in ("family", "child") and person.standing != "family":
            return None
        return next((rel for rel, words in self.words.relations.items() if any(self._has(person.role, w) for w in words)), None)

    def _kind(self, person: Person) -> tuple[str, str]:
        """(the official title, the matched words of the role title)."""
        for kind in self.words.kinds:
            hit = next((p for p in kind.patterns if self._has(person.role, p)), None)
            if hit:
                return kind.label, hit
        return self.words.plain.get(person.kind, self.words.plain.get("witness", "")), ""

    def _tokens(self, role: str) -> list[str]:
        """The words of a role title; an elided article or preposition (Italian "l'ispettore", French "l'inspecteur") is a word of its own, so the title word and the name that follows it are found."""
        if self.words.elisions:
            role = re.sub(rf"\b({'|'.join(map(re.escape, self.words.elisions))})(['’])(?=\w)", r"\1\2 ", role, flags=re.IGNORECASE)
        return role.split()

    @staticmethod
    def _join(tokens: list[str]) -> str:
        return re.sub(r"(['’]) (?=\w)", r"\1", " ".join(tokens)) if any(t.endswith(("'", "’")) for t in tokens) else " ".join(tokens)

    def _is_title(self, token: str, title_words: set[str], matched: str) -> bool:
        word = token.lower().strip(",.")
        return word in title_words or (self.words.affixed and bool(matched) and matched.lower() in word)

    def _restates(self, token: str, title: str, matched: str) -> bool:
        """A descriptor word that begins like a word of the title ("Investigatore" / "investigatrice", "Agente de policía" / "agentes") only says the title again."""
        size = self.cfg.restate_min_prefix
        word = _fold(token.strip(",.").lstrip("'’"))
        return len(word) >= size and any(len(w) >= size and w[:size] == word[:size] for w in (_fold(x) for x in f"{title} {matched}".split()))

    def _name(self, person: Person, matched: str) -> str:
        """The person's own name when the role title holds one right after the title words ("Detective Inspector Martin Thorpe"): the capitalized words that follow the title."""
        tokens = self._tokens(person.role)
        title_words = set(matched.lower().split()) if matched else set()
        last = max((i for i, t in enumerate(tokens) if self._is_title(t, title_words, matched)), default=-1)
        name: list[str] = []
        for token in tokens[last + 1:]:
            if not token[:1].isupper():
                break
            name.append(token.strip(",."))
        return " ".join(name) if last >= 0 else ""

    def _descriptor(self, person: Person, title: str, matched: str, name: str, limit: int, cut_clause: bool = True) -> str:
        """The words of the role title that tell a person apart, at most `limit` of them and always a complete phrase. A relative clause keeps its relative pronoun ("die Nachrichten las", "che ha letto i messaggi", "qui a lu
        les messages", "who read the messages"); the words that only say the title again are dropped (nothing left: no descriptor); a longer role is shortened before its first relative pronoun or comma (`cut_clause`), and the
        words a phrase cannot end on (articles, prepositions, conjunctions, auxiliaries, elided articles) are dropped from its end; nothing complete left is an empty descriptor."""
        title_words = {*matched.lower().split(), *name.lower().split()}
        tokens = self._tokens(person.role)
        last = max((i for i, t in enumerate(tokens) if self._is_title(t, title_words, matched)), default=-1)
        tail = tokens[last + 1:]
        relative = {w.lower() for w in self.words.relative_pronouns}
        if last >= 0 and tail and tail[0].lower().strip(",.") in relative:          # the clause that follows the title: its pronoun stays
            rest = [t for t in tail[1:] if not self._is_title(t, title_words, matched)]
            tokens = [tail[0].strip(","), *(rest[1:] if rest and rest[0].lower() == tail[0].lower().strip(",.") else rest)]          # German "die die Nachrichten las": the pronoun is the article, once
            if len(tokens) == 1:
                return ""
        else:
            tokens = [t for t in tokens if not self._is_title(t, title_words, matched) and not self._restates(t, title, matched)]
            while tokens and (tokens[0].lower() in self.words.skip_words or tokens[0].endswith(("'", "’"))):          # the article and the elided article that start what is left of the title
                tokens.pop(0)
        if len(tokens) > limit:
            tokens = tokens[:limit]
            if cut_clause:
                stops = [i for i, t in enumerate(tokens) if i and (t.lower() in self.words.clause_starts or t.endswith(","))]
                if stops:
                    tokens = tokens[:stops[0] + 1 if tokens[stops[0]].endswith(",") else stops[0]]
        dangling = {w.lower() for w in self.words.dangling_words}
        while tokens and (tokens[-1].lower().strip(",.") in dangling or tokens[-1][-1] in "'’" or tokens[-1].lower() in self.words.clause_starts):
            tokens.pop()
        return self._join(tokens).rstrip(",.")

    # -- the label -------------------------------------------------------------------------------------------------------
    def _mask(self, text: str, act: int) -> str:
        """A withheld name that is not yet told at `act` becomes a word that does not give it away."""
        for entry in self.entries:
            if act >= entry["reveal"]:
                continue
            word = self.words.victim_word if entry["role"] == "victim" else self.words.culprit_word
            for token in sorted(set(_WORD.findall(text)), key=len, reverse=True):
                base, suffix = re.match(r"(.*?)((?:['’]s)?)$", token).groups()
                if _fold(base) in entry["tokens"]:
                    text = re.sub(rf"(?<![\w]){re.escape(token)}(?![\w])", word + suffix, text)
        return text

    def _genitive(self, first: str) -> str:
        """The victim's first name as the relative's label writes it: the language's genitive, put on the name once (the adaptation's written form may already carry the ending)."""
        owner, rule = self.written.get(first, first), self.words.genitive
        if rule is None:
            return owner
        if rule.strip and owner == first + rule.strip:
            owner = first
        last = owner[-1].lower()
        if rule.harmony:
            vowel = next(ch for ch in reversed(owner.lower()) if ch in rule.vowels)
            ending = (rule.after_vowel if last in rule.vowels else "") + rule.harmony[vowel]
            return f"{owner}{rule.joiner}{ending}"
        return owner + (rule.bare_suffix if last in rule.bare_endings else rule.suffix)

    def label(self, role: str, act: int, shared: bool = False, longer: bool = False) -> str:
        person = self.people[role]
        if person.honorific:          # a person the source names by honorific (a judge) is shown as the source names the person: title first, then the name
            return self._checked(self._honorific(person), act)
        relation = self._relation(person)
        if relation:
            known = self.victim is not None and act >= self.victim["reveal"]
            word = self.gender.agree(self.words.relation_words.get(relation, relation), person.gender)          # a woman's friend/neighbour/relative title is the feminine form
            if known:
                first = self.victim["name"].split()[0]
                text = self.words.possessive.format(owner=self._genitive(first), relation=word)
            else:
                text = self.words.possessive_unknown.format(relation=word) if self.words.possessive_unknown else self.words.possessive.format(owner=self.words.owner_unknown, relation=word)
            return self._checked(text, act)
        title, matched = self._kind(person)
        title = self.gender.agree(title, person.gender)          # the title agrees with the speaker's gender ("Rechtsmedizinerin")
        name = self._name(person, matched)
        if name and FI.text_issues(name, act, {t: e["reveal"] for e in self.entries for t in e["tokens"]}):
            name = ""          # the story does not name this person yet
        text = f"{title}{self.words.separator + name if name else ''}"
        if shared and not name:
            descriptor = self.gender.agree(self._mask(self._descriptor(person, title, matched, name, self.cfg.max_descriptor_words_when_shared if longer else self.cfg.max_descriptor_words, cut_clause=not longer), act), person.gender)          # the words of the role title that the descriptor keeps agree with the gender, too
            if descriptor:
                text += f"{self.words.descriptor_join}{descriptor}"
        return self._checked(text, act)

    def _checked(self, text: str, act: int) -> str:
        names = {t: e["reveal"] for e in self.entries for t in e["tokens"]}
        if FI.text_issues(text, act, names):
            raise FI.PoirotViolation(f"the speaker label «{text}» says a withheld name before its act")
        return text

    def titles(self, roles: list[str], act: int) -> dict[str, str]:
        """The labels of the people who speak at `act`: people who share a title are told apart by a short descriptor; when that leaves two people with one label, the longer complete descriptor is tried, and a label
        two people still share raises `LabelMissing` (the viewer could not tell them apart)."""
        base = {r: self.label(r, act) for r in roles}
        count = {t: sum(1 for x in base.values() if x == t) for t in base.values()}
        out = {r: (self.label(r, act, shared=True) if count[t] > 1 else t) for r, t in base.items()}
        same = {r for r in roles if count[base[r]] > 1 and sum(1 for x in out.values() if x == out[r]) > 1}
        for role in same:
            out[role] = self.label(role, act, shared=True, longer=True)
        clash = sorted({t for t in out.values() if sum(1 for x in out.values() if x == t) > 1 and any(out[r] == t for r in same)})
        if clash:
            raise LabelMissing("people share one speaker label: " + ", ".join(clash))
        return out


def speaker_overlays(db, case, version, blocks: list[dict], avoid: list[tuple[float, float]]) -> list[dict]:
    """The speaker labels of a film as overlays (`kind` "speaker", film seconds): for each turn block of the spoken version that the voice manifest times, the label of its person from `lead_s` before to
    `tail_s` after; turns of one person less than `merge_gap_s` apart are one label, a label gives way to the next person's and stays out of the windows in `avoid` (the subscribe card). A person who speaks and
    gets no label raises `LabelMissing`."""
    settings = ai_config.audiodrama_settings().film_perspective.speaker_labels
    struct = json.loads(version.narrative_structure or "{}")
    meta = struct.get("perspective") or {}
    if not settings.enabled or not meta.get("paragraphs"):
        return []
    from app.agents.story import stored_sections
    from app.documentary.performance import (
        blueprint_and_plan_for_version,
        build_directed_performance,
    )

    language = version.language or "en"
    blueprint, plan = blueprint_and_plan_for_version(db, version)
    plan_blocks = build_directed_performance(stored_sections(version), language, blueprint, plan, perspective=meta)["blocks"]
    speaker = {b["block_id"]: b["speaker"] for b in plan_blocks if b.get("speaker")}
    beat = {b["block_id"]: (b["beats"][0]["beat_id"] if b.get("beats") else "") for b in plan_blocks}
    _, beat_acts = FI.withheld(db, case, struct)
    labeller = Labeller(language, entries_of(db, case), meta["roles"], meta.get("names"))
    turns = [(b["start"], b["end"], speaker[b["block_id"]], beat_acts.get(beat.get(b["block_id"], ""), 0)) for b in blocks if b.get("block_id") in speaker]
    by_act: dict[int, dict[str, str]] = {}
    everyone = sorted({t[2] for t in turns})
    for act in {t[3] for t in turns}:
        by_act[act] = labeller.titles(everyone, act)          # a title two people of the film share carries its descriptor wherever it is shown
    return overlays_from([(start, end, by_act[act][role], role) for start, end, role, act in turns], avoid, settings)


def overlays_from(turns: list[tuple[float, float, str, str]], avoid: list[tuple[float, float]], settings=None) -> list[dict]:
    """(start, end, label text, person) of the turns in film seconds -> the overlays: one label for turns of a person less than `merge_gap_s` apart, `lead_s` before and `tail_s` after, giving way to the next
    person's label and cut around the windows in `avoid`."""
    settings = settings or ai_config.audiodrama_settings().film_perspective.speaker_labels
    spans: list[list] = []
    for start, end, text, role in turns:
        if spans and spans[-1][2] == text and start - spans[-1][1] <= settings.merge_gap_s:
            spans[-1][1] = end
        else:
            spans.append([start, end, text, role])
    missing = {t[3] for t in turns} - {s[3] for s in spans}
    if missing:
        raise LabelMissing("no label for: " + ", ".join(sorted(missing)))
    out: list[dict] = []
    for i, (start, end, text, _) in enumerate(spans):
        lo = max(start - settings.lead_s, (spans[i - 1][1] + start) / 2 if i and spans[i - 1][2] != text else 0.0)
        hi = min(end + settings.tail_s, (end + spans[i + 1][0]) / 2 if i + 1 < len(spans) and spans[i + 1][2] != text else end + settings.tail_s)
        pieces = [(lo, hi)]
        for a, b in avoid:          # the subscribe card sits on the left, too: the label stays out of its window
            pieces = [p for lo_, hi_ in pieces for p in ((lo_, min(hi_, a)), (max(lo_, b), hi_)) if p[1] - p[0] > 0.3]
        out += [{"kind": "speaker", "text": text, "start": round(a, 3), "end": round(b, 3)} for a, b in pieces]
    return out
