"""The native adaptation of a film's spoken text (owner order 2026-12-09): the spoken version of another language is made FROM the source language's spoken version (the English one with the first-person
turns), adapted so that it reads as written for the language, not translated. It keeps the structure: the same beat ids, the same number of paragraphs per beat, the same people on the same paragraphs, and
the facts and names; it costs a few model calls per chunk of beats instead of research, a story plan and fact verification. The people get the voices of THEIR language (casting allocator, tones), the narrator
stays the narrator. The result is saved as a new spoken version of the language that carries the speaker metadata (`narrative_structure["perspective"]`) like the English one.

Reused: the Director agent with its own prompt `prompts/audiodrama/film_adaptation.md`, the language's voice rules and native layer (`DialogueWriter._prefix`), the craft checker, the Poirot rule and the casting
of `FilmPerspective`, the filler table, the turn rules (config `film_perspective`)."""

from __future__ import annotations

import json
import re

from app.agents.runner import run_agent
from app.agents.story import (
    _paragraphs,
    save_story_version,
    stored_sections,
    structure_without_text,
)
from app.audiodrama.dialogue import DialogueWriter
from app.audiodrama.dialogue_craft import CraftChecker
from app.audiodrama.film_perspective import KEPT, FilmPerspective, Turn
from app.audiodrama.models import Line
from app.audiodrama.performance import count_fillers
from app.core.prompts import prompt
from app.db.models import Case, StoryVersion
from app.documentary.spoken import _fold

_DIGIT = re.compile(r"\d")
_WORD = re.compile(r"[\w']+")


class AdaptationError(RuntimeError):
    """The adaptation cannot be made (no source with turns, or the model's answer stayed refused): the stage stops with the reason, no other text is used instead."""


def names_of(text: str) -> dict[str, str]:
    """The names of a text (capitalized words that do not open a sentence): folded -> as written."""
    found: dict[str, str] = {}
    for sentence in re.split(r"(?<=[.!?…])\s+|\n+", text or ""):
        for i, word in enumerate(_WORD.findall(sentence)):
            base = re.split(r"['’]", word)[0]
            if i and len(base) >= 3 and base[0].isupper():
                found.setdefault(_fold(base), base)
    return found


class FilmAdaptation(FilmPerspective):
    async def adapt(self, db, case: Case, master: StoryVersion, source: StoryVersion, language: str) -> StoryVersion:
        rules = self.cfg.film_adaptation
        struct = json.loads(source.narrative_structure or "{}")
        meta = struct.get("perspective")
        if not meta:
            raise AdaptationError(f"the {source.language} spoken version {source.id} has no first-person turns to adapt: the film's English text must come first")
        sections = stored_sections(source)
        paras = {s["id"]: _paragraphs(s["text"]) for s in sections}
        self.culprits, self.beat_acts = self._poirot(db, case, struct)
        ids = [s["id"] for s in sections]
        adapted: dict[str, list[str]] = {}
        open_findings: list[str] = []
        for start in range(0, len(ids), rules.chunk_beats):
            chunk = ids[start:start + rules.chunk_beats]
            got, left = await self._chunk(chunk, paras, meta, language)
            adapted.update(got)
            open_findings += left
        new = [{"id": s["id"], "text": "\n\n".join(adapted[s["id"]])} for s in sections]
        roles = {r: {k: v for k, v in x.items() if not k.startswith("voice_")} for r, x in meta["roles"].items()}
        turns = [Turn(beat, int(n), role, "", "") for beat, rows in meta["paragraphs"].items() for n, role in rows.items()]
        voices = self._voices(roles, turns, language)
        missing = sorted(set(roles) - set(voices))
        if missing:
            open_findings.append(f"no voice of the {language} pool fits {', '.join(missing)}: their turns stay with the narrator in the text but have no own voice")
        paragraphs = {sid: {n: r for n, r in rows.items() if r in voices} for sid, rows in meta["paragraphs"].items()}
        new_meta = {"roles": {r: {**roles[r], **voices[r]} for r in voices}, "paragraphs": {sid: rows for sid, rows in paragraphs.items() if rows},
                    "turns": sum(len(rows) for rows in paragraphs.values()), "open_findings": open_findings, "language": language, "adapted_from": source.id}
        critique = json.loads(source.critic_notes or "{}")
        plan = structure_without_text(json.loads(master.narrative_structure or "{}"))
        return save_story_version(
            db, case, plan, new, "\n\n".join(s["text"] for s in new), 0.0, None, "not_evaluated", critique, language, None, kind="spoken",
            writer_prompt="audiodrama/film_adaptation", master_version_id=master.id, native_quality_score=source.native_quality_score,
            semantic_consistency_score=source.semantic_consistency_score, factual_consistency_score=source.factual_consistency_score,
            extra_structure={**{k: struct[k] for k in KEPT if k in struct}, "perspective": new_meta, "perspective_source_version_id": source.id, "adapted_from_version_id": source.id})

    # -- one chunk of beats, with its repair rounds ---------------------------------------------------------------------------
    async def _chunk(self, chunk: list[str], paras: dict[str, list[str]], meta: dict, language: str) -> tuple[dict[str, list[str]], list[str]]:
        rules = self.cfg.film_adaptation
        filler_table = [f.text for f in self.cfg.performance.fillers.get(language, [])]
        payload = {"language": language, "narrator": self.cfg.narrator_names[0], "fillers_of_the_language": filler_table,
                   "beats": [{"id": b, "paragraphs": {str(i): p for i, p in enumerate(paras[b], 1)},
                              "turns": {n: {"role": r, "kind": meta["roles"][r].get("filler_class"), "age": meta["roles"][r].get("age"), "standing": meta["roles"][r].get("standing")}
                                        for n, r in (meta["paragraphs"].get(b) or {}).items()},
                              "withheld_until": self._withheld_in(b)} for b in chunk]}
        accepted: dict[str, list[str]] = {}
        refused: list[str] = []
        for _ in range(rules.max_rounds + 1):
            todo = [b for b in chunk if b not in accepted]
            user = json.dumps({**payload, "beats": [x for x in payload["beats"] if x["id"] in todo], "your_last_answer_was_refused_fix_this": refused}, ensure_ascii=False)
            data, _ = await self._run(f"Film adaptation {chunk[0]}-{chunk[-1]} {language}", lambda user=user: run_agent(
                "audiodrama_director", self.gen, user, system=prompt("audiodrama/film_adaptation"), prefix=DialogueWriter._prefix(language),
                cache_key=f"film{self.case_id or ''}:adaptation:{language}"), "drama_writer")
            refused = []
            for row in (data.get("beats") if isinstance(data, dict) else None) or []:
                beat = str(row.get("id")) if isinstance(row, dict) else ""
                if beat not in todo:
                    continue
                rows = [self._marks(str(p).strip(), language) for p in row.get("paragraphs") or []]
                why = self._problems_of(beat, rows, paras[beat], meta, language, row.get("names") or {})
                if why:
                    refused += [f"{beat}: {w}" for w in why]
                else:
                    accepted[beat] = rows
            refused += [f"{b}: missing in your answer" for b in todo if b not in accepted and not any(r.startswith(f"{b}:") for r in refused)]
            if all(b in accepted for b in chunk):
                return accepted, []
        raise AdaptationError(f"the adaptation of {chunk[0]}-{chunk[-1]} into {language} was refused after {rules.max_rounds + 1} rounds: " + "; ".join(refused[:8]))

    def _withheld_in(self, beat: str) -> list[str]:
        act = self.beat_acts.get(beat, 0)
        return sorted(name for name, reveal in self.culprits.items() if act < reveal)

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
        have = {_fold(w) for w in _WORD.findall(text)}
        for folded, name in names_of(" ".join(source)).items():
            if folded in rules.not_names:
                continue
            shown = str(written.get(name) or "")
            if folded not in have and not (shown and all(_fold(w) in have for w in _WORD.findall(shown))):
                why.append(f"the name {name} is lost (write it in your text and list it in names)")
        act = self.beat_acts.get(beat, 0)
        said = {_fold(w) for w in _WORD.findall(text)}
        early = [name for name, reveal in self.culprits.items() if name in said and act < reveal]
        if early:
            why.append(f"a culprit's name ({', '.join(early)}) before the story reveals it")
        craft = CraftChecker(self.cfg, language)
        for number, role in (meta["paragraphs"].get(beat) or {}).items():
            n = int(number)
            new, spec = rows[n - 1], meta["roles"][role]
            line = Line(id=f"{beat}:{n}", speaker=role, text=new)
            why += [m.split(": ", 1)[-1] for m in craft.months([line]) + craft.sources([line]) + craft.calques([line]) + craft.self_repeats([line]) + craft.grief_loops([line])]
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
