"""The craft checks of the written dialogue (text quality v3). People in a drama act and speak in the moment: they do not read a report, cite a source, recite a date, introduce themselves like a form, lecture, or
interrogate the whole scene; they do not say the same thing twice, address each other in every line, or talk in a polite strict turn-taking without a cut-off or a filler. Each rule here returns exact problems that go
back to the writer; every number and word list is in config (`dialogue.craft`)."""

from __future__ import annotations

import math
import re

from app.audiodrama.cards import CastPlan, SceneCard
from app.audiodrama.models import Line
from app.audiodrama.native_speech import native_speech, role_class
from app.audiodrama.settings import AudioDramaConfig

_WORD = re.compile(r"[\w‌]+")
_QUESTION = ("?", "؟")
_DASHES = ("—", "–")


def words_of(text: str) -> list[str]:
    return [w.lower() for w in _WORD.findall(text)]


def words_count(words: list[str], gram: tuple[str, ...]) -> int:
    return sum(1 for k in range(len(words) - len(gram) + 1) if tuple(words[k:k + len(gram)]) == gram)


def asks(line: Line) -> bool:
    return line.text.rstrip().endswith(_QUESTION)


class CraftChecker:
    def __init__(self, cfg: AudioDramaConfig, language: str):
        self.cfg, self.language = cfg, language
        self.rules = cfg.dialogue.craft
        self.sentences: list[str] = []         # the source sentences of the card's anchors (set by the writer; used only where the drama is in the source's language)

    # -- one scene ------------------------------------------------------------------------------------
    def scene(self, card: SceneCard, cast: CastPlan, spoken: list[Line]) -> list[str]:
        """The hard problems of the craft rules for the spoken lines of one scene (the narrator's lines are not in `spoken`)."""
        hard: list[str] = []
        if card.function != "court":
            hard += self.sources(spoken)
        hard += self.dates(spoken)
        hard += self.introductions(card, cast, spoken)
        hard += self.turns(card, spoken)
        hard += self.shape(spoken)
        hard += self.questions(spoken)
        hard += self.address(card, cast, spoken)
        hard += self.announcing(card, cast, spoken)
        hard += self.repeats([(card.id, spoken)])
        hard += self.circular(spoken)
        hard += self.self_repeats(spoken)
        hard += self.grief_loops(spoken)
        hard += self.calques(spoken)
        hard += self.address_avoid(card, cast, spoken)
        if self.language == self.rules.source_language:
            hard += self.transplant(spoken, self.sentences)
        hard += self.rates(spoken)
        return hard

    # -- what a character never says -------------------------------------------------------------------
    def sources(self, spoken: list[Line]) -> list[str]:
        found = []
        for line in spoken:
            low = line.text.lower()
            for phrase in self.rules.source_citing.get(self.language, []):
                if phrase.lower() in low:
                    found.append(f"{line.id}: a character cites a document or the press ({phrase!r}): people say what they saw, did or know in the moment, never what a report, a file or a newspaper says; a fact a person would not say aloud is cut or goes to the narrator in one short sentence")
                    break
        return found

    def dates(self, spoken: list[Line]) -> list[str]:
        """No month name in a character's mouth (a date is recited), and no line with more than `max_numbers_per_line` number words (ages, counts, times read out)."""
        found = []
        words = self.rules.date_recital.get(self.language)
        numbers = {w.lower() for w in self.rules.number_words.get(self.language, [])}
        for line in spoken:
            said = words_of(line.text)
            if words is not None and any(m.lower() in said for m in words.months):
                found.append(f"{line.id}: a date is recited (a month name): a person says 'this morning', 'yesterday', 'two days ago', never the calendar date, least of all to someone who was there")
            if numbers and sum(1 for w in said if w in numbers) > self.rules.max_numbers_per_line:
                found.append(f"{line.id}: numbers read out ({sum(1 for w in said if w in numbers)} number words in one line, at most {self.rules.max_numbers_per_line}): ages, counts and times are not recited; show them or leave them out")
        return found

    def introductions(self, card: SceneCard, cast: CastPlan, spoken: list[Line]) -> list[str]:
        """No self-introduction like a form in a person's first lines, unless the cast plan's method for the person is M2."""
        patterns = [re.compile(p, re.IGNORECASE) for p in self.rules.self_introduction.get(self.language, [])]
        found = []
        window = self.cfg.cards.first_turns
        for person in card.characters:
            if not person.first_appearance or person.role not in cast.names() or cast.role(person.role).introduction.method == "M2":
                continue
            mine = [i for i in spoken if i.speaker == person.role][:window]
            for line in mine:
                if any(p.search(line.text) for p in patterns):
                    found.append(f"{line.id}: {person.role} introduces itself like a form ('I am the ...'): another person says the title or name, or the situation shows the role; nobody tells a listener who they are")
                    break
        return found

    def transplant(self, spoken: list[Line], sentences: list[str]) -> list[str]:
        """A line may not share a run of `transplant_ngram_words` words with a source sentence (checked where the drama is written in the source's language); in another language the reviewer asks."""
        n = self.rules.transplant_ngram_words
        grams = {tuple(w[k:k + n]) for w in map(words_of, sentences) for k in range(len(w) - n + 1)}
        return [f"{i.id}: the line repeats the source's wording ({' '.join(g)!r}): invent how this person would say it, do not deliver the source's sentence" for i in spoken
                for g in [next((tuple(w[k:k + n]) for w in [words_of(i.text)] for k in range(len(w) - n + 1) if tuple(w[k:k + n]) in grams), None)] if g]

    # -- turns, questions, address -----------------------------------------------------------------------
    def turns(self, card: SceneCard, spoken: list[Line]) -> list[str]:
        """No long monologue turn, except for the talkative person the card shows by a trait."""
        talkative = card.trait_demo.role if card.trait_demo is not None and card.trait_demo.share_target > self.cfg.dialogue.talkative_min_share else None
        return [f"{i.id}: a turn of {len(i.text.split())} words, at most {self.rules.max_turn_words}: people speak in short turns; split it with the other person's reaction or an action, or cut it" for i in spoken
                if i.speaker != talkative and len(i.text.split()) > self.rules.max_turn_words]

    def shape(self, spoken: list[Line]) -> list[str]:
        """A speech starts with a word (not an ellipsis that continues the line before) and the same person does not speak twice in a row (one speech, or another person's reaction between)."""
        found = [f"{i.id}: the line starts with an ellipsis (a continuation of the line before): write one speech, or start with a word" for i in spoken if i.text.lstrip().startswith(("…", "..."))]
        found += [f"{b.id}: {b.speaker} speaks twice in a row ({a.id}, {b.id}): join them into one speech or put the other person's reaction between" for a, b in zip(spoken, spoken[1:], strict=False) if a.speaker == b.speaker and not b.continues]
        return found

    def questions(self, spoken: list[Line]) -> list[str]:
        """A scene that is mostly question and answer is an interrogation that recounts events instead of showing them."""
        if len(spoken) < self.rules.min_lines_for_share:
            return []
        found = []
        share = sum(1 for i in spoken if asks(i)) / len(spoken)
        if share > self.rules.max_question_share:
            found.append(f"{share:.0%} of the lines are questions, at most {self.rules.max_question_share:.0%}: show the event happening (people do and react, state, interrupt, refuse) instead of asking for it to be told")
        pairs = [n for n, (a, b) in enumerate(zip(spoken, spoken[1:], strict=False)) if asks(a) and a.speaker != b.speaker and not asks(b)]
        run = best = 0
        for before, n in zip([-9, *pairs], pairs, strict=False):
            run = run + 1 if n == before + 2 else 1
            best = max(best, run)
        if best > self.rules.max_qa_chain:
            found.append(f"{best} question-and-answer pairs in a row, at most {self.rules.max_qa_chain}: break the chain with an action, a reaction, a statement that is not an answer")
        return found

    def address(self, card: SceneCard, cast: CastPlan, spoken: list[Line]) -> list[str]:
        """A title, a name or a polite word of address (the cast's forms and the language's generic ones) in at most `max_vocative_line_share` of one person's lines (once in about eight lines)."""
        found = []
        generic = self.rules.generic_address.get(self.language, [])
        for role in card.speaking:
            mine = [i for i in spoken if i.speaker == role]
            if len(mine) < self.rules.vocative_min_lines or role not in cast.names():
                continue
            forms = {f for other in card.speaking if other != role and other in cast.names() for f in (*cast.role(other).introduction.tokens, cast.role(role).address_forms.get(other, ""))} - {""}
            forms |= set(generic)
            hits = sum(1 for i in mine if any(f in words_of(i.text) or (" " in f and f in i.text) for f in forms))
            allowed = max(1, math.floor(self.rules.max_vocative_line_share * len(mine)))
            if hits - 1 > allowed:         # the first one is the first meeting
                found.append(f"{role} addresses the other person (title, name, 'sir') in {hits} of {len(mine)} lines, at most {allowed} after the first meeting: say it at an emotional turn or to stop someone, otherwise just speak")
        return found

    def announcing(self, card: SceneCard, cast: CastPlan, spoken: list[Line]) -> list[str]:
        """People who know each other (close family, friends) never tell each other who they are: a line in which 'you' stands directly before the other person's role word ('you are the X') is a role announced
        for the listener's sake."""
        pronouns = {p.lower() for p in self.rules.you_pronouns.get(self.language, [])}
        known = {c.role for c in card.characters if c.grief_class in self.rules.announce_known_classes}
        found = []
        for line in spoken:
            if line.speaker not in known or asks(line):
                continue
            words = words_of(line.text)
            for other in known - {line.speaker}:
                if other not in cast.names():
                    continue
                tokens = {t.lower() for t in (*words_of(other), *(w for tok in cast.role(other).introduction.tokens for w in words_of(tok)))}
                if any(w in pronouns and any(t in x for x in words[i + 1:i + 1 + self.rules.announce_window_words] for t in tokens) for i, w in enumerate(words)):
                    found.append(f"{line.id}: {line.speaker} announces who {other} is ('you are the ...'): people who know each other never say it; show the relation by what they do, want or hide, and use the title or name only at an emotional turn")
                    break
        return found

    # -- repetition ---------------------------------------------------------------------------------------
    def repeats(self, scenes: list[tuple[str, list[Line]]]) -> list[str]:
        """The same line twice, or the same phrase (`repeat_ngram_words` words) in more than `repeat_max_lines` lines of the given scenes."""
        n = self.rules.repeat_ngram_words
        seen: dict[tuple[str, ...], list[str]] = {}
        exact: dict[str, str] = {}
        found: list[str] = []
        for _scene, lines in scenes:
            for line in lines:
                words = words_of(line.text)
                key = " ".join(words)
                if len(words) >= 2 and key in exact:
                    found.append(f"{line.id}: the same line as {exact[key]}: say it once")
                exact.setdefault(key, line.id)
                for gram in {tuple(words[k:k + n]) for k in range(len(words) - n + 1)}:
                    seen.setdefault(gram, []).append(line.id)
        reported: set[str] = set()
        for gram, ids in seen.items():
            if len(set(ids)) > self.rules.repeat_max_lines and not set(ids) <= reported:
                found.append(f"the phrase {' '.join(gram)!r} is in {len(set(ids))} lines ({', '.join(sorted(set(ids))[:5])}), at most {self.rules.repeat_max_lines}: say it once in different words or not again; an offer or a reassurance is made once")
                reported |= set(ids)
        return found

    def _clusters(self, lines: list[Line]) -> list[list[Line]]:
        """Groups of lines that say the same thing (their word sets overlap by `similar_line_jaccard`; lines under `similar_min_words` words are not compared)."""
        rules = self.rules
        sets = [(line, set(words_of(line.text))) for line in lines if len(words_of(line.text)) >= rules.similar_min_words]
        groups: list[list[tuple[Line, set[str]]]] = []
        for line, words in sets:
            for group in groups:
                if len(words & group[0][1]) / max(1, len(words | group[0][1])) >= rules.similar_line_jaccard:
                    group.append((line, words))
                    break
            else:
                groups.append([(line, words)])
        return [[line for line, _ in group] for group in groups if len(group) > 1]

    def circular(self, spoken: list[Line]) -> list[str]:
        """A scene in which the same question is asked more than `max_circular_questions` times (in other words but the same question) goes round in a circle."""
        return [f"{', '.join(i.id for i in group)}: the same question is asked {len(group)} times (at most {self.rules.max_circular_questions}): the scene goes in a circle; the second time the answer or the situation must have changed, or the person must do something else" for group in self._clusters([i for i in spoken if asks(i)])
                if len(group) > self.rules.max_circular_questions]

    def months(self, lines: list[Line]) -> list[str]:
        """A month name in a line (a calendar date read out): said by a narrator too it reads like a note."""
        words = self.rules.date_recital.get(self.language)
        return [f"{i.id}: a calendar date is read out (a month name): say 'that morning', 'a few weeks later', 'the next day'; a story is not a note" for i in lines
                if words is not None and any(m.lower() in words_of(i.text) for m in words.months)]

    def grief_loops(self, spoken: list[Line]) -> list[str]:
        """A turn that is only one feeling word said again and again ("I am broken, broken, that is the one word"): a turn of `diversity_min_words` words or more whose distinct words are fewer than `min_turn_diversity` of
        its words says almost nothing; a person who grieves says one concrete thing (a habit, an object, a question), or the narrator tells it."""
        found = []
        for line in spoken:
            words = [w for w in words_of(line.text) if len(w.replace("\u200c", "")) >= self.rules.repeat_min_letters - 1]
            if len(words) >= self.rules.diversity_min_words and len(set(words)) / len(words) < self.rules.min_turn_diversity:
                found.append(f"{line.id}: this turn repeats the same few words ({len(set(words))} different of {len(words)}): a person who grieves says one concrete thing (a habit, an object, what she cannot do), never just the feeling word again and again; or the narrator tells it and the person is silent")
        return found

    def self_repeats(self, spoken: list[Line]) -> list[str]:
        """A person who repeats herself unnaturally: the same word more than `max_word_run` times in a row inside a line ("my daughter, my daughter, my daughter"), a word of `repeat_min_letters` letters or more said more
        than `max_word_in_scene` times by one speaker in the scene, or the same first word starting more than `max_opener_share` of a speaker's lines (from `opener_min_lines`)."""
        rules, found = self.rules, []
        for line in spoken:
            words, run = words_of(line.text), 1
            for before, now in zip(words, words[1:], strict=False):
                run = run + 1 if now == before else 1
                if run == rules.max_word_run + 1:
                    found.append(f"{line.id}: the word {now!r} is said {rules.max_word_run + 1} times or more in a row: nobody repeats a word like that; say it once and let the pause or the next word carry the feeling")
                    break
        for role in dict.fromkeys(i.speaker for i in spoken):
            mine = [i for i in spoken if i.speaker == role]
            counts: dict[str, int] = {}
            for line in mine:
                for word in words_of(line.text):
                    if len(word.replace("\u200c", "")) >= rules.repeat_min_letters:
                        counts[word] = counts.get(word, 0) + 1
            worst = max(counts.items(), key=lambda kv: kv[1], default=("", 0))
            if worst[1] > rules.max_word_in_scene:
                found.append(f"{role} says {worst[0]!r} {worst[1]} times in this scene, at most {rules.max_word_in_scene}: a person who repeats one word again and again sounds unnatural; use other words, a silence or a different thought")
            grams: dict[tuple[str, ...], int] = {}
            for line in mine:
                words = words_of(line.text)
                for gram in {tuple(words[k:k + 2]) for k in range(len(words) - 1)}:
                    if sum(len(w.replace("\u200c", "")) for w in gram) >= 2 * rules.repeat_min_letters - 2:
                        grams[gram] = grams.get(gram, 0) + words_count(words, gram)
            phrase = max(grams.items(), key=lambda kv: kv[1], default=((), 0))
            if phrase[1] > rules.max_phrase_in_scene:
                found.append(f"{role} says {' '.join(phrase[0])!r} {phrase[1]} times in this scene, at most {rules.max_phrase_in_scene}: a phrase said again and again ('my daughter, my daughter') sounds unnatural; say it once")
            if len(mine) >= rules.opener_min_lines:
                openers = [words_of(i.text)[0] for i in mine if words_of(i.text)]
                top = max(set(openers), key=openers.count, default="")
                if top and openers.count(top) / len(openers) > rules.max_opener_share:
                    found.append(f"{role} starts {openers.count(top)} of {len(openers)} lines with {top!r}: vary how the sentences begin")
        return found

    def similar_across(self, scenes: list[tuple[str, list[Line]]]) -> list[str]:
        """A line (a fact, an instruction, an offer) that says what more than `max_similar_lines` lines of the drama say, or a line that repeats an earlier scene's line (including the last line of the drama)."""
        lines = [i for _, ls in scenes for i in ls]
        found = [f"{', '.join(i.id for i in group)}: the same thing is said in {len(group)} lines of the drama (at most {self.rules.max_similar_lines}): an instruction or fact is said once; later it is shown, answered or changed" for group in self._clusters(lines)
                 if len(group) > self.rules.max_similar_lines]
        owner = {i.id: sid for sid, ls in scenes for i in ls}
        found += [f"{group[-1].id}: repeats {group[0].id} of an earlier scene: cut it or say something new" for group in self._clusters(lines)
                  if len(group) == 2 and owner[group[0].id] != owner[group[-1].id] and group[-1] is lines[-1]]
        return found

    def calques(self, spoken: list[Line]) -> list[str]:
        """A line that contains a known word-for-word translation of the language (the native-speech layer's list with a pattern): a native says it differently."""
        found = []
        for line in spoken:
            for calque in native_speech(self.language).calques():
                if calque.pattern is not None and calque.pattern.search(line.text):
                    found.append(f"{line.id}: translationese ({calque.bad!r}): a native says {calque.good!r}; {calque.why}")
                    break
        return found

    def address_avoid(self, card: SceneCard, cast: CastPlan, spoken: list[Line]) -> list[str]:
        """A civilian who addresses a police role with a form the research says civilians never use for them (the layer's `avoid` list for civilian to police)."""
        def kind(role: str) -> str:
            return role_class(cast.role(role).function if role in cast.names() else "", self.rules.address_classes)
        found = []
        for line in spoken:
            if line.speaker not in cast.names():
                continue
            for other in card.speaking:
                if other != line.speaker and other in cast.names() and kind(other) != "civilian" and kind(line.speaker) == "civilian":
                    bad = [f for f in native_speech(self.language).avoided_forms("civilian", kind(other)) if f in line.text]
                    if bad:
                        found.append(f"{line.id}: {line.speaker} addresses {other} with {bad[0]!r}, which a civilian does not say to this role: use the form of the native-speech layer's address table")
                        break
        return found

    # -- the texture of speech -----------------------------------------------------------------------------
    def rates(self, spoken: list[Line]) -> list[str]:
        """A scene of `min_lines_for_rates` lines or more has cut-offs (a line ending with a dash that the next voice overruns). The repair is a rewrite of the lines, never a program insertion (the fillers are
        the performance pass's, which has the language's filler table)."""
        if len(spoken) < self.rules.min_lines_for_rates:
            return []
        found = []
        need = max(1, math.floor(self.rules.min_cutoffs_per_100_lines * len(spoken) / 100))
        cuts = sum(1 for a, b in zip(spoken, spoken[1:], strict=False) if a.unfinished and a.speaker != b.speaker)
        if cuts < need:
            found.append(f"{cuts} cut-offs in {len(spoken)} lines, at least {need}: where someone presses, panics or is stunned, the speaker's line ENDS WITH A DASH (—) in the middle of the thought and the next person starts over it; people also leave sentences half-finished")
        return found

    def bridge_plain(self, line: str, allow_date: bool) -> list[str]:
        """A narrator bridge is a plain spoken sentence: no digit, no month name (unless the card is a deliberate dated jump) and at most `max_bridge_numbers` number words; never a date, a count or a time read out like a note."""
        words = words_of(line)
        found = []
        if re.search(r"\d", line) and not allow_date:
            found.append("the narrator line has a digit: write it as a person says it aloud, without numbers")
        written = [w for w in self.cfg.narrator_style.written_words.get(self.language, []) if w in line.split()]
        if written:
            found.append(f"the narrator line uses written-language words ({', '.join(written)}): a bridge is spoken the way a person tells a friend (the voice rules of the language)")
        months = self.rules.date_recital.get(self.language)
        if months is not None and not allow_date and any(m.lower() in words for m in months.months):
            found.append("the narrator line reads a calendar date (a month name): say 'that evening', 'a few weeks later', never the date")
        numbers = {w.lower() for w in self.rules.number_words.get(self.language, [])}
        if numbers and sum(1 for w in words if w in numbers) > self.rules.max_bridge_numbers:
            found.append(f"the narrator line reads {sum(1 for w in words if w in numbers)} numbers (days, counts, ages), at most {self.rules.max_bridge_numbers}: a bridge is a plain spoken sentence, not a note")
        return found

    # -- the whole drama -----------------------------------------------------------------------------------
    def drama(self, scenes: list[tuple[SceneCard, list[Line]]]) -> list[str]:
        """The same phrase or line across scenes (a phrase of a few words in `repeat_max_lines` lines of the whole drama is a habit of the writer)."""
        pairs = [(c.id, lines) for c, lines in scenes]
        return [f"across scenes: {m}" for m in (*self.repeats(pairs), *self.similar_across(pairs))]

