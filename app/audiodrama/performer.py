"""The performance pass: the cast and stage director of the drama in one model stage. It takes a finished screenplay and returns, for every line, what a real person would say (fillers, repairs,
a delivery that changes inside the sentence, sounds that are no word) and where the voice stands in the scene's space. The writer role writes it (config models: drama_writer), one reviewer pass
reads the new character segments as a native speaker, the program checks every rule it can before anything is voiced."""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any

from app.agents.runner import run_agent
from app.agents.spoken_review import SpokenReviewer
from app.audiodrama.agents import DirectorError, Staged
from app.audiodrama.edit import edit_line
from app.audiodrama.models import Line, Script
from app.audiodrama.parser import ScriptParser
from app.audiodrama.performance import (
    PerformanceError,
    count_fillers,
    filler_target,
    markup_text,
    parse_markup,
)
from app.audiodrama.vocab import TRAITS
from app.core.prompts import prompt
from app.documentary.native import corrections_block

_WORD = re.compile(r"[\w‌]+")
_NUMBER = re.compile(r"[0-9۰-۹]+")
_TERMINAL = "…—–.؟?!"


def words_of(text: str) -> list[str]:
    return _WORD.findall(text.replace("…", " "))


class PerformanceDirector(Staged):
    def prefix(self, language: str) -> str:
        """The stable start of every call (the rules and the owner's corrections of the language), so the provider can cache it."""
        return prompt("audiodrama/performance_rules") + corrections_block(language)

    def tables(self, language: str) -> dict:
        perf, space = self.cfg.performance, self.cfg.space
        return {"deliveries": {k: {"speed": d.speed, "description": d.description} for k, d in perf.deliveries.items()},
                "nonverbal": list(perf.nonverbal), "fillers": [{"text": f.text, "kind": f.kind} for f in perf.fillers.get(language, [])],
                "spaces": {k: s.bed_prompt.split(",")[0] for k, s in space.spaces.items() if k != "none"},
                "perspectives": {k: p.description for k, p in space.perspectives.items()},
                "limits": {"speed_min": perf.speed_min, "speed_max": perf.speed_max, "max_segments": perf.max_segments_per_line}}

    def payload(self, script: Script, profiles: dict[str, dict[str, float]]) -> dict:
        cast = []
        for character in script.characters.values():
            profile = self.cfg.profile_of(profiles.get(character.key, {}) | character.profile)
            cast.append({"role": character.key, "description": character.description, "narrator": character.is_narrator, "gender": character.gender,
                         "traits": {t: round(profile[t], 2) for t in TRAITS},
                         "fillers_per_100_words": 0.0 if character.is_narrator else round(filler_target(profile, self.cfg), 1)})
        scenes = [{"id": scene.id, "lines": [{"id": i.id, "role": i.speaker, "tone": i.tone, "words": i.text} for i in scene.items if isinstance(i, Line)]} for scene in script.scenes]
        return {"language": script.language, "cast": cast, "tables": self.tables(script.language), "scenes": scenes}

    # -- the checks of what the model wrote --------------------------------------------------------
    def problems(self, script: Script, data: Any) -> list[str]:
        """What is wrong with the model's answer, before any of it is used: missing lines, unknown spaces or perspectives, bad markers, a narrator's words changed, a character's words changed beyond
        fillers and repairs (facts, numbers, a cut-off dash)."""
        space, perf = self.cfg.space, self.cfg.performance
        rows = {str(line.get("id")): line for scene in (data.get("scenes") if isinstance(data, dict) else None) or [] for line in scene.get("lines") or []}
        problems: list[str] = []
        for scene in (data.get("scenes") if isinstance(data, dict) else None) or []:
            if scene.get("space") not in space.spaces:
                problems.append(f"scene {scene.get('id')}: the space {scene.get('space')!r} is not one of {list(space.spaces)}")
        filler_words = {w for f in perf.fillers.get(script.language, []) for w in words_of(f.text)}
        for line in script.lines():
            row = rows.get(line.id)
            if row is None:
                problems.append(f"{line.id}: missing")
                continue
            new = str(row.get("text") or "")
            if row.get("perspective") not in space.perspectives:
                problems.append(f"{line.id}: the perspective {row.get('perspective')!r} is not one of {list(space.perspectives)}")
            try:
                plain, _ = parse_markup(new, self.cfg) if "<" in new else (new.strip(), [])
            except PerformanceError as e:
                problems.append(f"{line.id}: {e}")
                continue
            if script.characters[line.speaker].is_narrator:
                if words_of(plain) != words_of(line.text):
                    problems.append(f"{line.id}: the narrator's words must stay exactly: {line.text!r}")
                continue
            problems += [f"{line.id}: {m}" for m in self._character_problems(line, plain, filler_words)]
            if self._unsure_without_filler(new, plain, script.language):
                problems.append(f"{line.id}: an <unsure> segment must hesitate in words: put a filler of the table in it")
        problems += self._flat_scenes(script, rows)
        return problems

    def _unsure_without_filler(self, marked: str, plain: str, language: str) -> bool:
        if "<unsure" not in marked or not self.cfg.performance.fillers.get(language):
            return False
        _, segments = parse_markup(marked, self.cfg)
        return not any(count_fillers(s.text, self.cfg, language) for s in segments if s.kind == "speech" and s.delivery == "unsure")

    def _flat_scenes(self, script: Script, rows: dict[str, dict]) -> list[str]:
        """A scene of several people whose voices all stand at one perspective sounds flat (the check of the finished drama, here before it is voiced)."""
        out = []
        for scene in script.scenes:
            mine = [i for i in scene.items if isinstance(i, Line) and not script.characters[i.speaker].is_narrator and i.id in rows]
            if len(mine) < 6:
                continue
            top, count = Counter(rows[i.id].get("perspective") for i in mine).most_common(1)[0]
            if count / len(mine) > self.cfg.performance.checks.max_same_perspective_share:
                out.append(f"scene {scene.id}: {count} of {len(mine)} voices stand at {top!r}; let the people stand at different distances")
        return out

    def _character_problems(self, line: Line, plain: str, filler_words: set[str]) -> list[str]:
        old, new = words_of(line.text), words_of(plain)
        out = []
        if sorted(_NUMBER.findall(line.text)) != sorted(_NUMBER.findall(plain)):
            out.append("a number changed")
        kept = sum((Counter(old) & Counter(new)).values())
        if old and kept < 0.8 * len(old):
            out.append(f"only {kept} of {len(old)} original words are left: keep what is said, add only fillers, repeats and restarts")
        invented = [w for w in new if w not in set(old) and w not in filler_words]
        if new and len(invented) > 0.25 * len(new) + 1:
            out.append(f"{len(invented)} new words that are no filler ({' '.join(invented[:5])}): do not add content")
        if line.unfinished and not plain.rstrip().endswith(("—", "–")):
            out.append("a line cut off by the next voice must still end with its dash")
        if not plain.rstrip().endswith(tuple(_TERMINAL)):
            out.append("the line must end with a sentence mark")
        return out

    # -- hooks of a performance that goes beyond the markers (the feeling chain of `StatefulPerformer`) --------------------
    def extra_payload(self, script: Script) -> dict:
        return {}

    def extra_problems(self, script: Script, data: Any) -> list[str]:
        return []

    def finish(self, script: Script, rows: dict[str, dict]) -> None:
        """Last changes to the model's rows before they are written into the text."""

    # -- the pass -------------------------------------------------------------------------------------
    open_problems: list[str] = []         # variety findings (colour, distances) the model did not repair after the retries: recorded in the report, never hidden

    async def perform(self, script: Script, text: str, profiles: dict[str, dict[str, float]]) -> tuple[str, dict]:
        """The screenplay text with every line performed and staged. Returns the text and a record (the model's own answer, the segment review)."""
        language = script.language
        payload = {**self.payload(script, profiles), **self.extra_payload(script)}
        key = f"audiodrama{self.case_id or ''}:perform:{language}"
        data: Any = {}
        problems: list[str] = []
        for _ in range(self.cfg.act_retries + 1):
            if problems:
                payload["your_last_text_was_refused_fix_this"] = problems
            user = json.dumps(payload, ensure_ascii=False)
            data, _res = await self._run("Drama performance pass", lambda user=user: run_agent(
                "drama_writer", self.gen, user, system=prompt("audiodrama/performance_task"), prefix=self.prefix(language), cache_key=key, output="structured"), "drama_writer")
            problems = self.problems(script, data) + self.extra_problems(script, data)
            if not problems:
                break
        else:
            colour = self.cfg.performance.checks.colour_markers
            self.open_problems = [x for x in problems if any(m in x for m in colour)]
            structural = [x for x in problems if x not in self.open_problems]
            if structural:
                raise DirectorError("the performance pass was refused after retries: " + "; ".join(structural[:8]))
        rows = {str(line["id"]): line for scene in data["scenes"] for line in scene["lines"]}
        review = await self._review(script, rows)
        self.finish(script, rows)
        spaces = {scene["id"]: scene["space"] for scene in data["scenes"]}
        parser = ScriptParser(self.cfg)
        names = {v.id: v.name for pool in self.cfg.voices_by_language.values() for v in pool} | {self.cfg.narrator_voice_id: "Bill"}
        for line in list(script.lines()):
            row = rows[line.id]
            text = edit_line(text, parser.parse(text, language), line.id, {"text": row["text"], "perspective": row["perspective"]}, names)
        text = self._with_spaces(text, spaces, script)
        return text, {"model": data, "segment_review": review}

    async def _review(self, script: Script, rows: dict[str, dict]) -> dict:
        """One reviewer pass over the speech segments of the characters (not the narrator): a native reads each piece and corrects what no native would say. A correction is taken only when it keeps
        the number of fillers and passes the usual edit checks; the corrected piece goes back into the line's markers."""
        language = script.language
        items: dict[str, tuple[str, int, str]] = {}
        for line in script.lines():
            if script.characters[line.speaker].is_narrator:
                continue
            text = rows[line.id]["text"]
            if "<" not in text:
                continue
            _, segments = parse_markup(text, self.cfg)
            for index, seg in enumerate(segments):
                if seg.kind == "speech":
                    items[f"{line.id}.{index}"] = (line.id, index, seg.text)
        reviewer = SpokenReviewer(self._json_call)
        reviewed, calls = await reviewer.review(self.db, self.case_id, language, [{"id": k, "text": v[2]} for k, v in items.items()], None, "review",
                                                {k: reviewer.code_findings(language, v[2]) for k, v in items.items()}, cache_scope=f"audiodrama{self.case_id or ''}perform")
        record: dict[str, Any] = {"model_calls": calls, "changed": [], "kept_original": {}}
        for key, (line_id, index, old) in items.items():
            fixed = (reviewed.get(key) or {}).get("corrected")
            if not fixed or fixed.strip() == old.strip():
                continue
            problem = SpokenReviewer.correction_problem(old, fixed, language, False)
            if not problem and count_fillers(fixed, self.cfg, language) != count_fillers(old, self.cfg, language):
                problem = "the number of fillers changed"
            if problem:
                record["kept_original"][key] = problem
                continue
            _, segments = parse_markup(rows[line_id]["text"], self.cfg)
            segments[index].text = fixed.strip()
            rows[line_id]["text"] = markup_text(segments)
            record["changed"].append(key)
        return record

    async def _json_call(self, db, case_id, label: str, role: str, system: str, payload: dict, prefix: str | None = None, cache_key: str | None = None):
        user = json.dumps(payload, ensure_ascii=False)
        return await self._run(label, lambda: run_agent(role, self.gen, user, system=system, prefix=prefix, cache_key=cache_key), role)

    @staticmethod
    def _with_spaces(text: str, spaces: dict[str, str], script: Script) -> str:
        """The row «(space: x)» under each scene's heading (an existing one is replaced)."""
        rows = text.splitlines()
        headings = [i for i, row in enumerate(rows) if re.match(r"^(?:صحنه|scene|szene)\s*[\d۰-۹]+", row.strip(), re.IGNORECASE) and not row.startswith(" ")]
        for scene, heading in reversed(list(zip(script.scenes, headings, strict=True))):
            rule = heading + 1
            insert = rule + 1 if rule < len(rows) and re.match(r"^[=\-─]{4,}\s*$", rows[rule].strip()) else heading + 1
            if insert < len(rows) and rows[insert].startswith("(space:"):
                rows[insert] = f"(space: {spaces[scene.id]})"
            else:
                rows.insert(insert, f"(space: {spaces[scene.id]})")
        return "\n".join(rows)

