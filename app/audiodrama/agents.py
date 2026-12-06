"""The two model stages of the audio drama: the screenplay writer and the director of who speaks over whom and which sounds belong where."""

from __future__ import annotations

import json
import re
from dataclasses import asdict
from typing import Any

from sqlalchemy.orm import Session

from app.agents.runner import run_agent
from app.agents.spoken_review import SpokenReviewer
from app.audiodrama.models import Cue, DramaPlan, Interaction, Line, Script, SoundSpec
from app.audiodrama.parser import ScriptError, ScriptParser
from app.audiodrama.planner import InteractionPlanner
from app.audiodrama.source import CaseSource
from app.audiodrama.vocab import TRAITS, InteractionType
from app.core.ai_config import ai_config
from app.core.prompts import prompt
from app.documentary.native import corrections_block
from app.providers.generation import get_generation_provider
from app.services.tracking import stamp_run, track_run


class DirectorError(RuntimeError):
    pass


class _Staged:
    def __init__(self, db: Session | None = None, case_id: int | None = None, gen=None):
        self.db, self.case_id = db, case_id
        self.gen = gen or get_generation_provider()
        self.cfg = ai_config.audiodrama_settings()

    async def _run(self, label: str, call, role: str):
        """One model call (`call` runs the agent); with a case it is booked in the case's ledger."""
        if self.db is None:
            return await call()
        with track_run(self.db, self.case_id, label, input_summary=label) as run:
            out = await call()
            stamp_run(run, out[1] if isinstance(out, tuple) else out, role)
        return out


class DramaWriter(_Staged):
    async def _json(self, db, case_id, label: str, role: str, system: str, payload: dict, prefix: str | None = None, cache_key: str | None = None):
        """One JSON agent for the reviewer (its way of calling a model, booked like the writer's own calls)."""
        user = json.dumps(payload, ensure_ascii=False)
        return await self._run(label, lambda: run_agent(role, self.gen, user, system=system, prefix=prefix, cache_key=cache_key), role)

    async def native_review(self, script: Script, language: str, text: str = "") -> tuple[str, dict]:
        """The reviewer reads every spoken line of the script as a native speaker and corrects what a native speaker would not say. The words in the script change in place; in the
        screenplay `text`, each changed line is replaced where its words stand unchanged. A voice that is cut off keeps its dash. There is no English source to check a drama's invented
        everyday words against: the guards are the share of changed words, digits and names, and the reviewer checks no facts without a source."""
        lines = [i for scene in script.scenes for i in scene.items if isinstance(i, Line)]
        reviewer = SpokenReviewer(self._json)
        rows, calls = await reviewer.review(self.db, self.case_id, language, [{"id": i.id, "text": i.text} for i in lines], None, "review",
                                            {i.id: reviewer.code_findings(language, i.text) for i in lines}, cache_scope=f"audiodrama{self.case_id or ''}")
        record: dict[str, Any] = {"model_calls": calls, "changed": [], "kept_original": {}, "flagged": {i: r["problems"] for i, r in rows.items() if r.get("problems")}}
        for line in lines:
            fixed = rows[line.id].get("corrected")
            if not fixed or fixed.strip() == line.text.strip():
                continue
            problem = SpokenReviewer.correction_problem(line.text, fixed, language, False)
            if not problem and line.unfinished and not fixed.rstrip().endswith(("—", "–")):
                problem = "a cut-off line must end with its dash"
            if problem:
                record["kept_original"][line.id] = problem
                continue
            text = text.replace(line.text, fixed, 1)
            line.text = fixed
            record["changed"].append(line.id)
        return text, record

    async def write_acts(self, source: CaseSource, language: str, narrator_voice: dict, voices: list[dict], target_minutes: float) -> tuple[str, Script]:
        """The screenplay of the whole case, act by act, as the story plan has it: each call writes one act from the English text of that act and
        sees the end of what is written until now and the questions still open, so the riddle, the withheld names and the length follow the plan.
        The cast is made in the first act. A screenplay the program cannot read is asked for again once, with what was wrong."""
        prefix = prompt("audiodrama/drama_writer") + corrections_block(language)
        task = prompt("audiodrama/act_task")
        wpm = self.cfg.spoken_words_per_minute
        written: list[str] = []
        open_questions: list[str] = []
        scene_start = 1
        parser = ScriptParser(self.cfg)
        for index, act in enumerate(source.acts):
            words = round(target_minutes * wpm * source.share(act))
            payload = {"language": language, "central_question": source.central_question, "last_answer": source.last_answer,
                       "withheld_names": source.withheld_names, "act": act.plan, "act_source": act.text, "target_words": words,
                       "first_act": index == 0, "scene_start": scene_start, "narrator_voice": narrator_voice, "voices": voices, "traits": list(TRAITS),
                       "so_far": {"end_of_screenplay": "\n".join(written)[-self.cfg.so_far_chars:], "open_questions": open_questions}}
            key = f"audiodrama{self.case_id or ''}:acts:{language}"
            for _ in range(2):
                user = json.dumps(payload, ensure_ascii=False)
                result = await self._run(f"Drama Writer {act.id}", lambda user=user, key=key: run_agent("drama_writer", self.gen, user, system=task, prefix=prefix, cache_key=key), "drama_writer")
                try:
                    parser.parse(("\n".join(written) + "\n" + result.text) if index else result.text, language)
                    break
                except ScriptError as e:
                    payload["your_last_text_could_not_be_read"] = str(e)
            else:
                raise DirectorError(f"act {act.id} could not be read after two tries: {payload['your_last_text_could_not_be_read']}")
            written.append(result.text)
            scene_start += len(re.findall(r"(?m)^=+\s*$", result.text)) // 2
            open_questions = [q for q in open_questions if q not in (act.plan.get("resolved_loops") or [])] + list(act.plan.get("open_loops") or [])
        text = "\n\n".join(written)
        script = parser.parse(text, language)
        text, _record = await self.native_review(script, language, text)
        return text, script


class InteractionDirector(_Staged):
    @staticmethod
    def view(script: Script) -> dict:
        items = []
        for scene in script.scenes:
            for item in scene.items:
                row = asdict(item)
                row["type"] = type(item).__name__.lower()
                items.append({k: v for k, v in row.items() if v not in (None, "", False)} | {"scene": scene.id})
        return {"title": script.title, "language": script.language,
                "cast": [{"role": c.key, "narrator": c.is_narrator, "description": c.description} for c in script.characters.values()],
                "items": items}

    async def direct(self, script: Script) -> DramaPlan:
        """The plan of the script. A plan that does not pass the planner's checks is asked for again with the problems, `director_retries` times."""
        planner = InteractionPlanner(self.cfg)
        payload = self.view(script)
        prefix = prompt(ai_config.agents["interaction_director"].prompt)
        task = prompt("audiodrama/task_line")
        key = f"audiodrama{self.case_id or ''}:direct:{script.language}"
        problems: list[str] = []
        for _ in range(self.cfg.director_retries + 1):
            if problems:
                payload["your_last_plan_had_these_problems_fix_them"] = problems
            user = json.dumps(payload, ensure_ascii=False)
            data, _res = await self._run("Interaction Director", lambda user=user: run_agent(
                "interaction_director", self.gen, user, system=task, prefix=prefix, cache_key=key), "interaction_director")
            data = data if isinstance(data, dict) else {}
            self._add_cues(script, data.get("cues") or [])
            plan = self._plan(script, data)
            problems = self._missing_sounds(script, plan) + planner.validate(script, plan)
            if not problems:
                return plan
        raise DirectorError("the interaction plan is not usable: " + "; ".join(problems))

    @staticmethod
    def _add_cues(script: Script, rows: list[dict]) -> None:
        """A script that has no cues of its own (a plain list of speeches) gets the director's: sounds, music and pauses after named lines.
        A cue the script already has is not added twice (a second answer of the director repeats them)."""
        count = len(script.cues())
        known = {c.id for c in script.cues()}
        for row in rows:
            cue_id = str(row.get("cue_id") or f"D{count + 1:03d}")
            if cue_id in known or row.get("kind") not in ("sfx", "music", "silence"):
                continue
            known.add(cue_id)
            row["cue_id"] = cue_id
            count += 1
            script.insert_cues(row.get("after_line") or None, [Cue(
                id=cue_id, kind=row["kind"], text=str(row.get("prompt") or row.get("text") or ""),
                seconds=float(row["seconds"]) if row["kind"] == "silence" else None)])

    @staticmethod
    def _missing_sounds(script: Script, plan: DramaPlan) -> list[str]:
        return [f"{c.id}: no sound given for this cue" for c in script.cues() if c.kind != "silence" and c.id not in plan.sounds]

    @staticmethod
    def _plan(script: Script, data: dict) -> DramaPlan:
        plan = DramaPlan()
        known = {t.value for t in InteractionType}
        for row in data.get("interactions") or []:
            if row.get("type") in known and row.get("line_id"):
                plan.interactions[row["line_id"]] = Interaction(
                    line_id=row["line_id"], type=InteractionType(row["type"]), reason=str(row.get("reason") or ""),
                    trigger_word=row.get("trigger_word"), trigger_text=row.get("trigger_text") or None)
        for row in (data.get("sounds") or []) + [r for r in data.get("cues") or [] if r.get("kind") in ("sfx", "music")]:
            if row.get("cue_id") and row.get("prompt"):
                plan.sounds[row["cue_id"]] = SoundSpec(
                    cue_id=row["cue_id"], prompt=str(row["prompt"]), seconds=min(22.0, max(0.5, float(row.get("seconds") or 4))),
                    role="bed" if row.get("role") == "bed" else "event", until=str(row.get("until") or "scene_end"),
                    gain_db=float(row.get("gain_db", -12)), duck_db=float(row.get("duck_db", 0)))
        plan.profiles = {k: v for k, v in (data.get("profiles") or {}).items() if k in script.characters and isinstance(v, dict)}
        return plan
