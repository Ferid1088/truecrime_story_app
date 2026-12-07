"""The checks of the written dialogue against its card (master design section 6): who is introduced and how, names between people, the place named early and never by the narrator, the talkative person shown by
behaviour, the register's forbidden words, no fact told twice. Hard findings go back to the writer; warnings are reported."""

from __future__ import annotations

import math
import re
import statistics
from dataclasses import dataclass

from app.audiodrama.cards import CastPlan, SceneCard
from app.audiodrama.dialogue_craft import CraftChecker
from app.audiodrama.models import Line, Scene, Script
from app.audiodrama.settings import AudioDramaConfig
from app.audiodrama.source import CaseSource
from app.language_pipeline.riddle import name_leaks

_DIGIT = re.compile(r"[0-9۰-۹]")
_WORD = re.compile(r"[\w‌]+")


@dataclass
class DialogueFindings:
    hard: list[str]
    warn: list[str]


class DialogueChecker:
    def __init__(self, cfg: AudioDramaConfig, language: str, mode: str = ""):
        self.cfg, self.language, self.mode = cfg, language, mode
        self.rules = cfg.dialogue
        self.craft = CraftChecker(cfg, language)

    # -- one scene --------------------------------------------------------------------------------
    def scene(self, scene: Scene, script: Script, card: SceneCard, cast: CastPlan) -> DialogueFindings:
        if self.mode:
            from app.audiodrama.perspective import (
                PerspectiveChecker,  # the story mode's inspector replaces the dialogue rules (a narrator who hands over to first-person turns)
            )
            return DialogueFindings(PerspectiveChecker(self.cfg, self.language).scene(scene, script, card, cast), [])
        lines = [i for i in scene.items if isinstance(i, Line)]
        spoken = [i for i in lines if not script.characters[i.speaker].is_narrator]
        narrator = [i for i in lines if script.characters[i.speaker].is_narrator]
        hard: list[str] = []
        warn: list[str] = []
        text = " ".join(i.text for i in lines)
        for line in lines:
            if _DIGIT.search(line.text):
                hard.append(f"{line.id}: digits in the words; numbers are written in words as they are said")
            for word in self.rules.banned_words.get(self.language, []):
                if word in line.text and not script.characters[line.speaker].is_narrator:
                    hard.append(f"{line.id}: the bookish word {word!r} in a character's mouth")
        for line in lines:
            for word in self.rules.banned_words.get(self.language, []):
                if word in line.text and script.characters[line.speaker].is_narrator:
                    hard.append(f"{line.id}: the bookish word {word!r} in the narrator's words")
        stray = {i.speaker for i in spoken} - set(card.speaking)
        if stray:
            hard.append(f"speakers that are not in the card: {sorted(stray)}")
        silent = [r for r in card.speaking if not any(i.speaker == r for i in spoken)]
        if silent:
            hard.append(f"people of the card who never speak: {silent}: every person of a scene has lines (a role with no line is cut from the card, not left silent)")
        if card.function == "court":
            hard += [f"{i.id}: the form {w!r} is a procedure of another country" for i in lines for w in self.rules.forbidden_procedure.get(self.language, []) if w in i.text]
        hard += self._place(card, spoken, narrator)
        hard += self._introductions(card, cast, spoken)
        hard += self._vocatives(card, cast, spoken, text)
        hard += self._talkative(card, spoken)
        hard += self._titles(card, cast, text)
        warn += self._anchors(card, text)
        hard += self._filler_starts(spoken)
        hard += self.craft.scene(card, cast, spoken)
        warn += self._length(card, lines)
        warn += self._fillers(card, cast, spoken)
        return DialogueFindings(hard, warn)

    def _place(self, card: SceneCard, spoken: list[Line], narrator: list[Line]) -> list[str]:
        found = []
        first = " ".join(i.text for i in spoken[:self.cfg.cards.first_turns])
        if card.place_words and not any(w in first for w in card.place_words):
            found.append(f"none of the place words {card.place_words} is spoken in the first {self.cfg.cards.first_turns} lines: the listener must be told where we are by a person")
        for line in narrator:
            if any(w in line.text for w in card.place_words):
                found.append(f"{line.id}: the narrator says where we are; a person must say it")
        return found

    def _introductions(self, card: SceneCard, cast: CastPlan, spoken: list[Line]) -> list[str]:
        found, window = [], self.cfg.cards.first_turns
        for person in card.characters:
            if not person.first_appearance or person.role not in cast.names():
                continue
            intro = cast.role(person.role).introduction
            first = next((k for k, line in enumerate(spoken) if line.speaker == person.role), None)
            if first is None:
                found.append(f"{person.role} never speaks in its own first scene")
                continue
            near = [line for line in spoken[max(0, first - window):first + window + 1] if intro.method == "M2" or line.speaker != person.role]
            joined = " ".join(line.text for line in near)
            missing = [t for t in intro.tokens if t not in joined]
            if missing:
                found.append(f"{person.role} appears for the first time without being introduced: {missing} not said by another person within {window} turns (the plan: {intro.line})")
        return found

    def _vocatives(self, card: SceneCard, cast: CastPlan, spoken: list[Line], text: str) -> list[str]:
        if len(text.split()) < self.rules.min_vocatives_words:
            return []
        count = 0
        generic = {w.lower() for w in self.rules.craft.generic_address.get(self.language, [])}       # a polite word of address (Herr, Frau, sir) is a title said between people, also for a role that is a job description without a name
        for line in spoken:
            count += len(generic & {w.lower() for w in _WORD.findall(line.text)})
            for other in card.speaking:
                if other == line.speaker or other not in cast.names():
                    continue
                forms = {*cast.role(other).introduction.tokens, *(cast.role(r).address_forms.get(other, "") for r in card.speaking if r != other and r in cast.names())} - {""}
                count += sum(line.text.count(f) for f in forms)
        return [f"{count} names or titles said between people, at least {self.rules.min_vocatives} in a scene of this length"] if count < self.rules.min_vocatives else []

    def _talkative(self, card: SceneCard, spoken: list[Line]) -> list[str]:
        demo = card.trait_demo
        if demo is None or demo.share_target <= self.rules.talkative_min_share:
            return []                      # only a talkative person (a share of the words the card asks for) can be measured; a terse or a hesitant trait is shown by the writer and judged by the reviewer
        words = lambda ls: sum(len(i.text.split()) for i in ls)      # noqa: E731
        mine = [i for i in spoken if i.speaker == demo.role]
        others = [i for i in spoken if i.speaker != demo.role]
        found = []
        share = words(mine) / max(1, words(spoken))
        if share < self.rules.talkative_min_share:
            found.append(f"{demo.role} has {share:.0%} of the words, at least {self.rules.talkative_min_share:.0%} to show the trait: rewrite so that this person talks in long turns (forty words and more, a story, a worry, a question after a question) and the others get one short sentence each; the facts the others must say are said in those short sentences or by this person's own talk")
        if mine and others and statistics.median(len(i.text.split()) for i in mine) < self.rules.talkative_turn_ratio * statistics.median(len(i.text.split()) for i in others):
            found.append(f"the median turn of {demo.role} is not {self.rules.talkative_turn_ratio:g} times the others'")
        cutoffs = sum(1 for a, b in zip(spoken, spoken[1:], strict=False) if a.speaker != demo.role and a.unfinished and b.speaker == demo.role)
        if cutoffs < self.rules.talkative_min_cutoffs:
            found.append(f"{demo.role} cuts the others off {cutoffs} times, at least {self.rules.talkative_min_cutoffs}: twice another person starts a sentence and is overrun: that line ENDS WITH A DASH (—) and the next line is {demo.role}'s")
        return found

    def _titles(self, card: SceneCard, cast: CastPlan, text: str) -> list[str]:
        found = []
        for rule in self.rules.title_forms.get(self.language, []):
            for role in card.speaking:
                if role in cast.names() and cast.role(role).function == rule.function:
                    wrong = rule.male if cast.role(role).gender == "female" else rule.female
                    found += [f"the {rule.function} is a {cast.role(role).gender} person: the form {w!r} is wrong" for w in wrong if w in text]
        return found

    def _anchors(self, card: SceneCard, text: str) -> list[str]:
        found = []
        for anchor in card.anchors:
            if anchor.callback or not anchor.keywords:
                continue
            hits = sum(1 for k in anchor.keywords if k in text)
            if hits < math.ceil(self.rules.anchor_keyword_share * len(anchor.keywords)):
                found.append(f"anchor {anchor.id} ({anchor.claim}) is not played: {hits} of its keywords {anchor.keywords} are spoken")
        return found

    def _filler_starts(self, spoken: list[Line]) -> list[str]:
        starts, run, found = self.rules.filler_starts.get(self.language, []), 0, []
        for line in spoken:
            run = run + 1 if any(line.text.startswith(s) for s in starts) else 0
            if run > self.rules.max_consecutive_filler_starts:
                found.append(f"{line.id}: two lines in a row start with a filler")
        return found

    def _length(self, card: SceneCard, lines: list[Line]) -> list[str]:
        words = sum(len(i.text.split()) for i in lines)
        if card.words_target and not self.rules.words_min_share * card.words_target <= words <= self.rules.words_max_share * card.words_target:
            return [f"{words} words against the card's {card.words_target} (a warning: the story takes the time it needs)"]
        return []

    def _fillers(self, card: SceneCard, cast: CastPlan, spoken: list[Line]) -> list[str]:
        from app.audiodrama.performance import count_fillers
        warn = []
        for role in card.speaking:
            if role not in cast.names():
                continue
            cls = cast.role(role).filler_class
            mine = [i for i in spoken if i.speaker == role]
            words = sum(len(i.text.split()) for i in mine)
            if cls in self.cfg.fillers_by_class and words >= 60:
                rate = sum(count_fillers(i.text, self.cfg, self.language) for i in mine) * 100 / words
                target = self.cfg.fillers_by_class[cls]
                if rate > target / self.rules.fillers_tolerance + 1:
                    warn.append(f"{role}: {rate:.1f} fillers per 100 words, the class {cls} uses about {target:g}")
        return warn

    # -- the whole drama ---------------------------------------------------------------------------
    def drama(self, scenes: list[tuple[SceneCard, list[Line], list[Line]]], source: CaseSource, cast: CastPlan) -> list[str]:
        """Across scenes: no anchor's keywords played again in a later scene (or by the narrator) unless declared a callback, the narrator's share, the withheld names. `scenes` holds (card, spoken, narrator)."""
        found: list[str] = []
        if self.mode:
            return self.craft.drama([(card, spoken) for card, spoken, _ in scenes])
        if self.cfg.redundancy.enabled:
            for j, (card, spoken, narrator) in enumerate(scenes):
                text = " ".join(i.text for i in (*spoken, *narrator))
                own = {r for a in card.anchors for r in a.refs}
                for card_i, _, _ in scenes[:j]:
                    for anchor in card_i.anchors:
                        if anchor.callback or set(anchor.refs) & own or len(anchor.keywords) < self.cfg.redundancy.min_keywords:
                            continue
                        if sum(1 for k in anchor.keywords if k in text) >= self.cfg.redundancy.min_keywords:
                            found.append(f"scene {card.id} says again what {card_i.id} played (anchor {anchor.id}: {anchor.claim}): a fact is told once")
        found += self.craft.drama([(card, spoken) for card, spoken, _ in scenes])
        total = sum(len(i.text.split()) for _, s, n in scenes for i in (*s, *n))
        narrator_words = sum(len(i.text.split()) for _, _, n in scenes for i in n)
        if total and narrator_words / total > self.cfg.narrator_limits.share_max:
            found.append(f"the narrator has {narrator_words / total:.0%} of the words, at most {self.cfg.narrator_limits.share_max:.0%}")
        plan = {"acts": [{"id": a.id} for a in source.acts], "withheld_names": cast.withheld(source.withheld_names)}
        for card, spoken, narrator in scenes:
            found += name_leaks(plan, f"[[ACT:{card.act}]]\n" + "\n".join(i.text for i in (*spoken, *narrator)))
        return found
