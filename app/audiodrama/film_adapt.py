"""The native adaptation of a film's spoken text (owner order 2026-12-09): the spoken version of another language is made FROM the source language's spoken version (the English one with the first-person
turns), adapted so that it reads as written for the language, not translated. It keeps the structure: the same beat ids, the same number of paragraphs per beat, the same people on the same paragraphs, and
the facts and names; it costs a few model calls per chunk of beats instead of research, a story plan and fact verification. The people get the voices of THEIR language (casting allocator, tones), the narrator
stays the narrator. The result is saved as a new spoken version of the language that carries the speaker metadata (`narrative_structure["perspective"]`) like the English one.

Reused: the Director agent with its own prompt `prompts/audiodrama/film_adaptation.md`, the language's voice rules and native layer (`DialogueWriter._prefix`), the craft checker, the Poirot rule and the casting
of `FilmPerspective`, the filler table, the turn rules (config `film_perspective`)."""

from __future__ import annotations

import asyncio
import json
import math
import re

from app.agents.runner import agent_def, run_agent
from app.agents.story import (
    _paragraphs,
    save_story_version,
    stored_sections,
    structure_without_text,
)
from app.audiodrama.dialogue import DialogueWriter
from app.audiodrama.dialogue_craft import CraftChecker
from app.audiodrama.film_perspective import KEPT, FilmPerspective, Turn
from app.audiodrama.grammar_review import GrammarGate
from app.audiodrama.models import Line
from app.audiodrama.performance import count_fillers
from app.audiodrama.text_gender import TextGender
from app.audiodrama.title_gender import TitleGender
from app.core.ai_config import ai_config
from app.core.prompts import prompt
from app.db.models import Case, StoryVersion
from app.documentary import film_integrity
from app.documentary.film_length import target_minutes, word_budget
from app.documentary.spoken import _fold
from app.naming.spellings import collisions

_DIGIT = re.compile(r"\d")
_WORD = re.compile(r"[\w']+")


class AdaptationError(RuntimeError):
    """The adaptation cannot be made (no source with turns, or the model's answer stayed refused): the stage stops with the reason, no other text is used instead."""


def names_of(text: str) -> dict[str, str]:
    """The names of a text: runs of capitalized words that do not open a sentence (a closing quote after the full stop ends it too; "New Addington", "Bromley Magistrates' Court" are one name each), folded -> as written."""
    found: dict[str, str] = {}
    for sentence in re.split(r"(?<=[.!?…])[\"”’')]*\s+|\n+", text or ""):
        run: list[str] = []
        for i, word in enumerate([*_WORD.findall(sentence), ""]):
            base = re.split(r"['’]", word)[0]
            if i and len(base) >= 3 and base[0].isupper():
                run.append(base)
            elif run:
                found.setdefault(" ".join(_fold(w) for w in run), " ".join(run))
                run = []
    return found


def uses_adaptation(language: str, cfg=None) -> bool:
    """Whether a language's spoken text of a film is adapted from the source language's spoken text (config `film_adaptation.languages`): every language but the source language is."""
    return language in (cfg or ai_config.audiodrama_settings()).film_adaptation.languages


async def adaptation_source(languages: list[str], spoken: dict, source_done: asyncio.Event, newest, cfg=None):
    """The spoken version an adapted language is made from. When the job also makes the source language, its branch is waited for (`source_done`) and its version is the source; otherwise `newest()` finds the
    source language's newest spoken version of this film. No source is an error with the reason, never another text."""
    source_language = (cfg or ai_config.audiodrama_settings()).film_adaptation.source_language
    if source_language in languages:
        await source_done.wait()
    row = spoken.get(source_language) or newest(source_language)
    if row is None:
        raise AdaptationError(f"no {source_language} spoken version exists for this film: the {source_language} text comes first and the other languages are adapted from it (config audiodrama.film_adaptation)")
    return row


class FilmAdaptation(GrammarGate, FilmPerspective):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.titles: dict[str, dict[str, str]] = {}            # an English role key -> its title and one line of who it is, in the language
        self.genders: dict[str, TextGender] = {}              # a language -> its gender word tables
        self.written_names: dict[str, str] = {}              # a name as the source spells it -> as the language writes it (the speaker labels and the name checks use it)
        self.film_words = 0                                  # the most words the whole adapted film may have (config `length_fit`: the estimate stays under the film-length limit)
        self.source_words = 0                                # the words of the source text, to split the film budget over the chunks

    async def adapt(self, db, case: Case, master: StoryVersion, source: StoryVersion, language: str) -> StoryVersion:
        rules = self.cfg.film_adaptation
        struct = json.loads(source.narrative_structure or "{}")
        meta = struct.get("perspective")
        if not meta:
            raise AdaptationError(f"the {source.language} spoken version {source.id} has no first-person turns to adapt: the film's English text must come first")
        sections = stored_sections(source)
        paras = {s["id"]: _paragraphs(s["text"]) for s in sections}
        first = sections[0]["id"]
        fit = self.cfg.length_fit
        self.film_words = word_budget(language, sum(len(rows) for rows in paras.values()), target_minutes(case), fit.plan_pause_minutes)
        self.source_words = sum(len(p.split()) for rows in paras.values() for p in rows)
        self.culprits, self.beat_acts = self._poirot(db, case, struct)
        ids = [s["id"] for s in sections]
        adapted: dict[str, list[str]] = {}
        open_findings: list[str] = []
        for start in range(0, len(ids), rules.chunk_beats):
            chunk = ids[start:start + rules.chunk_beats]
            got, left = await self._chunk(chunk, paras, meta, language)
            adapted.update(got)
            open_findings += left
        if film_integrity.disclosure_issues(source, source.language) == []:
            adapted[first][0] = film_integrity.disclosure(language)          # the disclosure is the program's: the first paragraph is the language's own words of it, whatever the model wrote
        new = [{"id": s["id"], "text": "\n\n".join(adapted[s["id"]])} for s in sections]
        titled = {r: {**{k: v for k, v in x.items() if not k.startswith("voice_")}, "who": self.titles.get(r, {}).get("who") or x.get("who", "")} for r, x in meta["roles"].items()}
        name = {r: self.titles[r]["title"] if r in self.titles else r for r in titled}           # the people are known by their title in the language everywhere downstream (performer, screenplay, speaker names)
        roles = {name[r]: x for r, x in titled.items()}
        turns = [Turn(beat, int(n), name[role], "", "") for beat, rows in meta["paragraphs"].items() for n, role in rows.items()]
        voices = self._voices(roles, turns, language)
        missing = sorted(set(roles) - set(voices))
        if missing:
            open_findings.append(f"no voice of the {language} pool fits {', '.join(missing)}: their turns stay with the narrator in the text but have no own voice")
        paragraphs = {sid: {n: name[r] for n, r in rows.items() if name[r] in voices} for sid, rows in meta["paragraphs"].items()}
        new_meta = {"roles": {r: {**roles[r], **voices[r]} for r in voices}, "paragraphs": {sid: rows for sid, rows in paragraphs.items() if rows},
                    "turns": sum(len(rows) for rows in paragraphs.values()), "open_findings": open_findings, "language": language, "adapted_from": source.id, "share": meta.get("share"), "names": self.written_names}
        critique = json.loads(source.critic_notes or "{}")
        plan = structure_without_text(json.loads(master.narrative_structure or "{}"))
        saved = save_story_version(
            db, case, plan, new, "\n\n".join(s["text"] for s in new), 0.0, None, "not_evaluated", critique, language, None, kind="spoken",
            writer_prompt="audiodrama/film_adaptation", master_version_id=master.id, native_quality_score=source.native_quality_score,
            semantic_consistency_score=source.semantic_consistency_score, factual_consistency_score=source.factual_consistency_score,
            extra_structure={**{k: struct[k] for k in KEPT if k in struct}, "perspective": new_meta, "perspective_source_version_id": source.id, "adapted_from_version_id": source.id})
        saved = film_integrity.ensure_disclosure(db, case, master, saved, language)
        film_integrity.assert_clean(db, case, saved, language)
        return saved

    # -- one chunk of beats, with its repair rounds ---------------------------------------------------------------------------
    async def _chunk(self, chunk: list[str], paras: dict[str, list[str]], meta: dict, language: str) -> tuple[dict[str, list[str]], list[str]]:
        rules = self.cfg.film_adaptation
        craft = self.cfg.dialogue.craft
        budget = self._chunk_budget(chunk, paras)
        filler_table = [f.text for f in self.cfg.performance.fillers.get(language, [])]
        payload = {"language": language, "narrator": self.cfg.narrator_names[0], "fillers_of_the_language": filler_table,
                   "beats": [{"id": b, "paragraphs": {str(i): p for i, p in enumerate(paras[b], 1)},
                              "turns": {n: {"role": r, "kind": meta["roles"][r].get("filler_class"), "age": meta["roles"][r].get("age"), "standing": meta["roles"][r].get("standing"), "gender": meta["roles"][r].get("gender")}
                                        for n, r in (meta["paragraphs"].get(b) or {}).items()},
                              "words_allowed": {str(i): self._budget(p) for i, p in enumerate(paras[b], 1)},
                              "hesitation_sound_required_in_turns_of_at_least_words": self._hesitation_roles(b, meta),
                              "names_to_list": self._names_to_list(paras[b]),
                              "withheld_until": self._withheld_in(b)} for b in chunk],
                   "words_budget": {"all_beats_together_at_most": budget, "whole_film_at_most": self.film_words},
                   "repeat_limits_per_paragraph": {"same_word_at_most": craft.max_word_in_scene, "same_two_words_at_most": craft.max_phrase_in_scene, "words_of_at_least_letters": craft.repeat_min_letters},
                   "gender_agreement": self.cfg.film_adaptation.gender_agreement[language].note,
                   "role_titles_so_far": {r: t["title"] for r, t in self.titles.items()}}
        accepted: dict[str, list[str]] = {}
        refused: list[str] = []
        last: dict[str, list[str]] = {}
        last_names: dict[str, dict] = {}
        for _ in range(rules.max_rounds + 1):
            todo = [b for b in chunk if b not in accepted]
            user = json.dumps({**payload, "beats": [x for x in payload["beats"] if x["id"] in todo], "your_last_answer_was_refused_fix_this": refused,
                               "your_last_answer_for_these_beats": {b: {"paragraphs": last[b], "names": last_names.get(b, {})} for b in todo if b in last}}, ensure_ascii=False)
            data, _ = await self._run(f"Film adaptation {chunk[0]}-{chunk[-1]} {language}", lambda user=user: run_agent(
                "audiodrama_director", self.gen, user, system=prompt("audiodrama/film_adaptation"), prefix=DialogueWriter._prefix(language),
                cache_key=f"film{self.case_id or ''}:adaptation:{language}"), "drama_writer")
            refused = []
            passed: dict[str, list[str]] = {}
            for row in (data.get("beats") if isinstance(data, dict) else None) or []:
                beat = str(row.get("id")) if isinstance(row, dict) else ""
                if beat not in todo:
                    continue
                rows = [self._marks(str(p).strip(), language) for p in row.get("paragraphs") or []]
                last[beat] = rows
                last_names[beat] = row.get("names") or {}
                why = self._problems_of(beat, rows, paras[beat], meta, language, row.get("names") or {})
                if not why:
                    self.written_names.update({str(k): str(v) for k, v in (row.get("names") or {}).items() if v})
                why += self._titles_of(beat, data, meta, language)
                if not why:
                    why = self._gender_problems(beat, rows, meta, language)
                if why:
                    refused += [f"{beat}: {w}" for w in why]
                else:
                    passed[beat] = rows
            if over := self._over_budget(chunk, {**accepted, **passed}, last, paras, budget):
                refused.append(over)
                accepted.clear()
                passed.clear()
            for beat, why in (await self._gender_review(passed, paras, meta, language)).items():
                refused += [f"{beat}: {w}" for w in why]
                passed.pop(beat)
            refused += await self._grammar_refusals(passed, list(passed), language, meta)
            accepted.update(passed)
            refused += [f"{b}: missing in your answer" for b in todo if b not in accepted and not any(r.startswith(f"{b}:") for r in refused)]
            if all(b in accepted for b in chunk):
                return accepted, []
        raise AdaptationError(f"the adaptation of {chunk[0]}-{chunk[-1]} into {language} was refused after {rules.max_rounds + 1} rounds: " + "; ".join(refused[:8]))

    def _text_gender(self, language: str) -> TextGender:
        if language not in self.genders:
            self.genders[language] = TextGender(language, self.cfg)
        return self.genders[language]

    def _gender_problems(self, beat: str, rows: list[str], meta: dict, language: str) -> list[str]:
        """The deterministic gender check: a speaker's own words (first-person adjective, participle, role noun) and the narrator's sentence that introduces the speaker agree with the gender of the cast data; the word and the paragraph are named."""
        checker, turns, why = self._text_gender(language), meta["paragraphs"].get(beat) or {}, []
        for number, role in turns.items():
            n, gender = int(number), str(meta["roles"][role].get("gender") or "")
            if wrong := checker.first_person(rows[n - 1], gender):
                why.append(f"paragraph {n}: the speaker is {gender} and says about themselves {', '.join(map(str, wrong))}: first-person adjectives, participles and role nouns take the {gender} form")
            if n > 1 and str(n - 1) not in turns and (wrong := checker.about_person(rows[n - 2], self.titles[role]["title"], gender)):
                why.append(f"paragraph {n - 1}: the narrator introduces «{self.titles[role]['title']}» ({gender}) with {', '.join(map(str, wrong))}: role nouns, articles and pronouns about the person take the {gender} form")
        return why

    async def _gender_review(self, passed: dict[str, list[str]], paras: dict[str, list[str]], meta: dict, language: str) -> dict[str, list[str]]:
        """One cheap model call for the beats that passed the other checks: it lists every word of the text (a speaker's own words, the narrator's and other speakers' words about a person: noun, article, pronoun,
        adjective, participle) that contradicts the person's gender. Gender comes from the cast data of a speaker, else from the English pronouns of the source paragraph. An answer that is no list is a failed
        stage, never a pass; the words it names are given back to the model with their beat and paragraph."""
        if not passed:
            return {}
        beats = []
        for beat, rows in passed.items():
            turns, paragraphs = meta["paragraphs"].get(beat) or {}, {}
            for n, text in enumerate(rows, 1):
                role = turns.get(str(n))
                paragraphs[str(n)] = {"text": text, "english": paras[beat][n - 1], "speaker": self.titles[role]["title"] if role else "narrator", "speaker_gender": meta["roles"][role].get("gender") if role else None}
            beats.append({"id": beat, "paragraphs": paragraphs})
        user = json.dumps({"language": language, "gender_agreement": self.cfg.film_adaptation.gender_agreement[language].note, "beats": beats, "gender_review": True}, ensure_ascii=False)
        agent = self.cfg.film_adaptation.gender_review_agent
        data, _ = await self._run(f"Film gender review {next(iter(passed))}-{next(reversed(passed))} {language}", lambda: run_agent(agent, self.gen, user, system=prompt("audiodrama/film_gender_review")), agent_def(agent).role)
        issues = data.get("issues") if isinstance(data, dict) else None
        if not isinstance(issues, list):
            raise AdaptationError(f"the gender review of {next(iter(passed))}-{next(reversed(passed))} ({language}) did not answer with a list of issues: the check failed and the text is not accepted")
        found: dict[str, list[str]] = {}
        for issue in issues:
            beat, number = str(issue.get("beat")) if isinstance(issue, dict) else "", str(issue.get("paragraph")) if isinstance(issue, dict) else ""
            if beat not in passed or not number.isdigit() or not 1 <= int(number) <= len(passed[beat]):
                raise AdaptationError(f"the gender review of {language} names an issue that points at no paragraph of the checked beats: {issue}")
            found.setdefault(beat, []).append(f"paragraph {number}: gender disagreement «{issue.get('word')}», write «{issue.get('should_be')}» ({issue.get('why')})")
        return found

    def _names_to_list(self, source: list[str]) -> list[str]:
        """The names of the English paragraphs of a beat, each under its exact English spelling: the answer lists every one of them in "names" (key: this spelling, value: the name as the paragraphs write it)."""
        return [name for folded, name in names_of(" ".join(source)).items() if any(w not in self.cfg.film_adaptation.not_names for w in folded.split())]

    def _chunk_budget(self, chunk: list[str], paras: dict[str, list[str]]) -> int:
        """The words of the film budget that belong to these beats: the film budget in the share of the source words the beats hold."""
        return math.floor(self.film_words * sum(len(p.split()) for b in chunk for p in paras[b]) / max(1, self.source_words))

    @staticmethod
    def _over_budget(chunk: list[str], answered: dict[str, list[str]], last: dict[str, list[str]], paras: dict[str, list[str]], budget: int) -> str:
        """The refusal when the beats of the chunk together have more words than their share of the film budget (a beat without a usable answer counts with its last answer, else with the source words); it says how many words to cut."""
        words = {b: len(" ".join(answered.get(b) or last.get(b) or paras[b]).split()) for b in chunk}
        total = sum(words.values())
        if total <= budget:
            return ""
        return (f"the beats together have {total} words, at most {budget} fit the film: cut {total - budget} words or more, mostly in the narrator's paragraphs, with no fact, name or number lost "
                f"(words now: {', '.join(f'{b} {n}' for b, n in words.items())})")

    def _budget(self, source: str) -> list[int]:
        """The fewest and the most words an adapted paragraph may have (the length ratio of config `film_adaptation` applied to the English paragraph), told to the model so that it does not have to guess."""
        rules, words = self.cfg.film_adaptation, len(source.split())
        return [math.ceil(words * rules.min_length_ratio), math.floor(words * rules.max_length_ratio)]

    def _hesitation_roles(self, beat: str, meta: dict) -> dict[str, int]:
        """The turns of this beat whose speaker must have a hesitation sound once the turn has `min_filler_role_words` words (the same rule `_problems_of` applies), by paragraph number."""
        fp = self.cfg.film_perspective
        return {n: fp.min_filler_role_words for n, r in (meta["paragraphs"].get(beat) or {}).items()
                if self._class(r, meta) in ("witness", "family", "child") and float(meta["roles"][r].get("hesitation") or 0) >= 0.4}

    def _titles_of(self, beat: str, data: dict, meta: dict, language: str) -> list[str]:
        """The people of this beat's turns need a title and a line of who they are in the language (no English reaches the performer); a title given once stays."""
        given = {str(k): v for k, v in ((data.get("roles") if isinstance(data, dict) else None) or {}).items() if isinstance(v, dict)}
        why = []
        for role in dict.fromkeys((meta["paragraphs"].get(beat) or {}).values()):
            if role in self.titles:
                continue
            row = given.get(role) or {}
            title, who = self._marks(str(row.get("title") or "").strip(), language), self._marks(str(row.get("who") or "").strip(), language)
            if not title or not who:
                why.append(f"roles: give the person «{role}» a title as the narrator says it in the language and one sentence of who the person is, both in the language")
            elif wrong := self._gender_conflicts(title, str(meta["roles"][role].get("gender") or ""), language):
                why.append(f"roles: the title «{title}» of «{role}» has the form of the other gender ({', '.join(wrong)}) but the person is {meta['roles'][role].get('gender')}: write the article and the title word in the {meta['roles'][role].get('gender')} form")
            elif self._english(f"{title} {who}", language):
                why.append(f"roles: the title or the line of «{role}» holds English words: {', '.join(self._english(f'{title} {who}', language))}")
            else:
                self.titles.setdefault(role, {"title": title, "who": who})
        return why

    def _gender_conflicts(self, title: str, gender: str, language: str) -> list[str]:
        words = self.cfg.film_perspective.speaker_labels.languages.get(language)
        return TitleGender(words).conflicts(title, gender) if words else []

    def _english(self, text: str, language: str) -> list[str]:
        """What is left of the source language in an adapted text: Latin letters in an Arabic-script language, else words of `english_only_words`."""
        if language in self.cfg.punctuation.arabic_script_languages:
            return sorted(set(re.findall(r"[A-Za-z]+", text)))
        banned = set(self.cfg.film_adaptation.english_only_words) - set(self.cfg.film_adaptation.english_words_valid_in.get(language, []))
        return sorted({w for w in _WORD.findall(text.lower()) if w in banned})

    @staticmethod
    def _class(role: str, meta: dict) -> str:
        return str(meta["roles"][role].get("filler_class") or "")

    def _withheld_in(self, beat: str) -> list[str]:
        act = self.beat_acts.get(beat, 0)
        return sorted(name for name, reveal in self.culprits.items() if act < reveal)

    @staticmethod
    def _pieces(text: str) -> set[str]:
        """The folded words of a text, a word with an apostrophe in each of its pieces too (Italian "L'Evening", French "d'Arsenal": the name behind an elided article counts as written)."""
        return {_fold(piece) for word in _WORD.findall(text) for piece in [word, *re.split(r"['’]", word)] if piece}

    def _with_stripped_affixes(self, words: set[str], language: str) -> set[str]:
        """The words of a text and each of them without the one-piece prefixes and the possessive endings of the language (config `attached_prefixes`: وميتشام is "and Mitcham"; `attached_suffixes`: German Sarahs is Sarah's), so a name inside one is found."""
        rules = self.cfg.film_adaptation
        prefixes, suffixes = rules.attached_prefixes.get(language, []), rules.attached_suffixes.get(language, [])
        todo, seen = list(words), set(words)
        while todo:
            word = todo.pop()
            for rest in [word[len(p):] for p in prefixes if word.startswith(p)] + [word[:-len(x)] for x in suffixes if word.endswith(x)]:
                if len(rest) >= 3 and rest not in seen:
                    seen.add(rest)
                    todo.append(rest)
        return seen

    # -- the checks ------------------------------------------------------------------------------------------------------
    def _problems_of(self, beat: str, rows: list[str], source: list[str], meta: dict, language: str, written: dict) -> list[str]:
        rules, fp, why = self.cfg.film_adaptation, self.cfg.film_perspective, []
        if len(rows) != len(source) or any(not r for r in rows):
            return [f"{len(rows)} paragraphs, exactly {len(source)} non-empty ones are needed (same as the English, same order)"]
        for n, (new, old) in enumerate(zip(rows, source, strict=True), 1):
            ratio = len(new.split()) / max(1, len(old.split()))
            if not rules.min_length_ratio <= ratio <= rules.max_length_ratio:
                why.append(f"paragraph {n}: {len(new.split())} words against {len(old.split())} in the English (between {rules.min_length_ratio:g} and {rules.max_length_ratio:g} times)")
            if _DIGIT.search(new):
                why.append(f"paragraph {n}: digits; numbers, years and times are written in words")
        text = " ".join(rows)
        listed = {t for value in written.values() for t in re.findall(r"[\w']+", str(value).lower())}
        left = [w for w in self._english(text, language) if w.lower() not in listed]
        if left:
            why.append(f"English words left in the text: {', '.join(left)}; write everything in the language (only real names stay)")
        source_cues = self.cfg.film_perspective.gender_cues.get(rules.source_language)
        if source_cues:
            kept = [w for words in source_cues.honorifics.values() for w in words if re.search(rf"(?<![\w]){re.escape(w)}\.?\s+(?:{'|'.join(map(re.escape, source_cues.judicial))})", text)]
            if kept:
                why.append(f"the English form of address ({', '.join(sorted(set(kept)))} ...) is left in the text; write the judge's title in the language (the title word of a judge, then the name)")
        turns = meta["paragraphs"].get(beat) or {}
        by_kind: dict[str, list[str]] = {}
        for n, new in enumerate(rows, 1):
            by_kind.setdefault(self._class(turns[str(n)], meta) if str(n) in turns else "narrator", []).append(new)
        for kind, spoken in by_kind.items():
            found = [w for w in self.cfg.film_adaptation.class_forbidden_words.get(language, {}).get(kind, []) if re.search(rf"(?<![\w']){re.escape(w)}(?![\w'])", " ".join(spoken).lower())]
            if found:
                why.append(f"{kind}: the spoken forms {', '.join(found)} are not used by this kind of speaker (clean, plain speech)")
        have = self._with_stripped_affixes(self._pieces(text), language)
        given = [({_fold(w) for w in _WORD.findall(key)}, sorted(self._pieces(str(value)))) for key, value in written.items()]
        for folded, name in names_of(" ".join(source)).items():
            parts = [w for w in folded.split() if w not in rules.not_names]
            listed_parts = set().union(*(own for own, shown in given if shown and all(w in have for w in shown)))
            if any(w not in have and w not in listed_parts for w in parts):
                entry = next((str(value) for key, value in written.items() if value and set(parts) & {_fold(w) for w in _WORD.findall(key)}), None)
                if entry:
                    why.append(f"the name {name} is lost: names lists it as «{entry}» but your paragraphs do not write it that way; the value in names must be the name letter for letter as it stands in your paragraphs")
                else:
                    why.append(f"the name {name} is lost (write it in your text and list it in names under the key «{name}», with the value exactly as your paragraphs write it)")
        for name, other in collisions({**self.written_names, **{str(k): str(v) for k, v in written.items() if v}}).items():
            why.append(f"the name {name} is written like the different word «{other}» (its last word is the same as the word listed for «{other}»); spell {name} letter by letter from its sounds, so no reader takes it for «{other}»")
        act = self.beat_acts.get(beat, 0)
        said = self._pieces(text)
        early = [name for name, reveal in self.culprits.items() if name in said and act < reveal]
        if early:
            why.append(f"a culprit's name ({', '.join(early)}) before the story reveals it")
        craft = CraftChecker(self.cfg, language)
        for number, role in (meta["paragraphs"].get(beat) or {}).items():
            n = int(number)
            new, spec = rows[n - 1], meta["roles"][role]
            line = Line(id=f"{beat}:{n}", speaker=role, text=new)
            why += [f"paragraph {n}: " + m.removeprefix(f"{line.id}: ") for m in craft.months([line]) + craft.sources([line]) + craft.calques([line]) + craft.self_repeats([line]) + craft.grief_loops([line])]
            if any(re.search(p, new, re.IGNORECASE) for p in fp.blocked_statements.get(language, [])):
                why.append(f"paragraph {n}: says what no voice may say (a grief label such as 'I am broken', a confession in a killer's voice, sexual violence)")
            if "?" in new or "؟" in new:
                why.append(f"paragraph {n}: a person tells, never asks the listener")
            fillers = count_fillers(new, self.cfg, language)
            if fillers > fp.max_fillers_per_turn:
                why.append(f"paragraph {n}: more than {fp.max_fillers_per_turn} hesitation sounds: a tic")
            if spec.get("filler_class") in fp.expert_classes and fillers > 1:
                why.append(f"paragraph {n}: an officer or examiner is calm and clean: at most one hesitation sound")
            if spec.get("filler_class") in ("witness", "family", "child") and float(spec.get("hesitation") or 0) >= 0.4 and len(new.split()) >= fp.min_filler_role_words and not fillers:
                why.append(f"paragraph {n}: a witness or relative of this kind has a hesitation sound of the language in a turn of this length")
        why += [m.split(": ", 1)[-1] for m in craft.calques([Line(id=f"{beat}:n", speaker="narrator", text=text)])]
        return list(dict.fromkeys(why))
