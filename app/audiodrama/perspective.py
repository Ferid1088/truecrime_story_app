"""The multi-perspective story mode: the inspector's code checks of a card written as a central narrator with first-person turns of characters (owner spec `docs/audiodrama_panel/multiperspective_spec.md`). The text is
the same screenplay format as a drama (a speech per role), so parser, performance, voices, mix and listener are unchanged; what changes is how the story is distributed and what is checked: no dialogue between
characters, short first-person turns, the narrator carries the backbone and introduces each voice, no mechanical narrator-character pattern, few voices. The craft checks that still apply (a document cited, a date
recited, repeated or circular lines, translationese) are the same ones as in the drama."""

from __future__ import annotations

import re

from app.audiodrama.cards import CastPlan, SceneCard
from app.audiodrama.dialogue_craft import CraftChecker, asks, words_of
from app.audiodrama.models import Line, Scene, Script
from app.audiodrama.settings import AudioDramaConfig

MODE = "multiperspective"
_DIGIT = re.compile(r"[0-9۰-۹]")


class PerspectiveChecker:
    def __init__(self, cfg: AudioDramaConfig, language: str):
        self.cfg, self.language, self.rules = cfg, language, cfg.perspective
        self.craft = CraftChecker(cfg, language)

    def scene(self, scene: Scene, script: Script, card: SceneCard, cast: CastPlan) -> list[str]:
        """The hard problems of one card's text (the narrator's lines and the characters' first-person turns)."""
        lines = [i for i in scene.items if isinstance(i, Line)]
        narrator = [i for i in lines if script.characters[i.speaker].is_narrator]
        spoken = [i for i in lines if not script.characters[i.speaker].is_narrator]
        hard = [f"{i.id}: digits in the words; numbers are written in words as they are said" for i in lines if _DIGIT.search(i.text)]
        hard += [f"{i.id}: the bookish word {w!r}" for i in lines for w in self.cfg.dialogue.banned_words.get(self.language, []) if w in i.text]
        stray = {i.speaker for i in spoken} - set(card.speaking)
        if stray:
            hard.append(f"speakers that are not in the card: {sorted(stray)}")
        hard += self._balance(narrator, spoken)
        hard += [f"{i.id}: a narrator speech of {len(i.text.split())} words, at most {self.rules.narrator_max_turn_words}: a long summary is cut into parts with a character's turn between, or told shorter; no list of facts" for i in narrator if len(i.text.split()) > self.rules.narrator_max_turn_words]
        hard += [] if card.date_said_aloud.strip() else self.craft.months(narrator)         # a card that says its date aloud on purpose (a jump over days) may name the month
        silent = [r for r in card.speaking if not any(i.speaker == r for i in spoken)]
        if silent:
            hard.append(f"people of the card who never speak: {silent}: every person the plan gives a voice speaks in the card (a role with no turn is cut from the card, not left silent)")
        if card.words_target >= self.rules.min_turns_words and len(spoken) < self.rules.min_turns_per_card:
            hard.append(f"{len(spoken)} first-person turns in a card of {card.words_target} words, at least {self.rules.min_turns_per_card}: hand over to the people who lived it where their view adds more than narration")
        hard += self._turns(lines, script, spoken)
        hard += self._pattern(lines, script)
        hard += self._identified(lines, script, card, cast)
        hard += self.craft.sources(spoken) + self.craft.dates(spoken) + self.craft.repeats([(card.id, lines)]) + self.craft.circular(spoken) + self.craft.self_repeats(spoken) + self.craft.grief_loops(spoken) + self.craft.calques(lines) + self.craft.address_avoid(card, cast, spoken)
        return hard

    def _balance(self, narrator: list[Line], spoken: list[Line]) -> list[str]:
        words = lambda ls: sum(len(i.text.split()) for i in ls)       # noqa: E731
        total = max(1, words(narrator) + words(spoken))
        share = words(narrator) / total
        found = []
        if share < self.rules.narrator_min_share:
            found.append(f"the narrator has {share:.0%} of the words, at least {self.rules.narrator_min_share:.0%}: the narrator is the backbone (time, place, context, chronology, suspense, bridges); a character speaks only where the first-person view adds more")
        if share > self.rules.narrator_max_share and spoken:
            found.append(f"the narrator has {share:.0%} of the words, at most {self.rules.narrator_max_share:.0%} in a card that hands over to characters: let the character who lived it say the part that is personal")
        if len({i.speaker for i in spoken}) > self.rules.max_voices_per_card:
            found.append(f"{len({i.speaker for i in spoken})} character voices in one card, at most {self.rules.max_voices_per_card}: a minor person gets a voice only where it materially improves the story")
        return found

    def _turns(self, lines: list[Line], script: Script, spoken: list[Line]) -> list[str]:
        found = [f"{i.id}: a first-person turn of {len(i.text.split())} words, at most {self.rules.max_character_turn_words}: a character speaks briefly and the narrator takes over" for i in spoken if len(i.text.split()) > self.rules.max_character_turn_words]
        found += [f"{i.id}: a first-person turn of {len(i.text.split())} words, at least {self.rules.min_character_turn_words}: a voice must justify itself, a fragment is for the narrator" for i in spoken if len(i.text.split()) < self.rules.min_character_turn_words]
        if spoken and sum(1 for i in spoken if asks(i)) / len(spoken) > self.rules.max_character_question_share:
            found.append("characters ask questions: this is a story told by people who lived it, not an interview or a conversation; remove the questions (a rhetorical one at most)")
        run = 0
        for line in lines:
            run = run + 1 if not script.characters[line.speaker].is_narrator else 0
            if run == self.rules.max_consecutive_character_turns + 1:
                found.append(f"{line.id}: more than {self.rules.max_consecutive_character_turns} character turns in a row: the narrator guides between perspectives (a handover is a few words)")
        for a, b in zip(lines, lines[1:], strict=False):
            if not script.characters[a.speaker].is_narrator and not script.characters[b.speaker].is_narrator and a.speaker == b.speaker:
                found.append(f"{b.id}: the same person speaks twice in a row: one turn")
        return found

    def _pattern(self, lines: list[Line], script: Script) -> list[str]:
        """The strict narrator, character, narrator, character ... pattern more than `max_alternation_run` times in a row is mechanical."""
        kinds = ["N" if script.characters[i.speaker].is_narrator else "C" for i in lines]
        run = best = 0
        for k, a, b in zip(kinds, kinds[1:], kinds[2:], strict=False):
            run = run + 1 if (k, a, b) in (("N", "C", "N"), ("C", "N", "C")) else 0
            best = max(best, run)
        return [f"the narrator, character, narrator, character pattern runs through {best + 2} turns without a break: vary it (two character perspectives answering each other, a narrator stretch of several lines, a character continuing after a short bridge)"] if best + 2 > self.rules.max_alternation_run * 2 else []

    def _identified(self, lines: list[Line], script: Script, card: SceneCard, cast: CastPlan) -> list[str]:
        """Audio-first identification: before a character's first turn in the card the narrator (or the character's own words) names the role or name, so the listener knows who speaks."""
        found, seen = [], set()
        for index, line in enumerate(lines):
            who = line.speaker
            if script.characters[who].is_narrator or who in seen or who not in cast.names():
                continue
            seen.add(who)
            tokens = [t for t in (*cast.role(who).introduction.tokens, who) if t]
            window = lines[max(0, index - self.rules.identify_window_lines):index + 1]
            if not any(t in w.text or set(words_of(t)) <= set(words_of(w.text)) for t in tokens for w in window):
                found.append(f"{line.id}: {who} speaks for the first time in this card and the listener is not told who it is (the narrator names the role or name just before, one of {tokens}): audio-first identification")
        return found
