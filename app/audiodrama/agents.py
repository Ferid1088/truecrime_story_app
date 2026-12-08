"""The two model stages of the audio drama: the screenplay writer and the director of who speaks over whom and which sounds belong where."""

from __future__ import annotations

import json
import re
from dataclasses import asdict
from typing import Any

from sqlalchemy.orm import Session

from app.agents.runner import run_agent
from app.agents.spoken_review import SpokenReviewer
from app.audiodrama.balance import (
    act_problems,
    assign_voices,
    drama_problems,
    narrator_style,
    recast_text,
)
from app.audiodrama.edit import replace_line
from app.audiodrama.models import Cue, DramaPlan, Interaction, Line, Script, SoundSpec
from app.audiodrama.parser import ScriptError, ScriptParser
from app.audiodrama.planner import InteractionPlanner
from app.audiodrama.source import CaseSource
from app.audiodrama.vocab import TRAITS, InteractionType
from app.core.ai_config import ai_config
from app.core.prompts import PromptNotFound, prompt
from app.documentary.native import corrections_block
from app.documentary.persian_pronunciation import fix_may
from app.language_pipeline.riddle import name_leaks
from app.providers.generation import get_generation_provider
from app.services.tracking import stamp_run, track_run


class DirectorError(RuntimeError):
    pass


def drama_prefix(language: str) -> str:
    """The stable start of every writer call: the rules, the language's street-voice block and the owner's corrections of that language."""
    voices = f"audiodrama/voices_{language}"
    try:
        block = prompt(voices)
    except PromptNotFound:
        block = prompt("audiodrama/voices_plain")
    return prompt("audiodrama/drama_writer") + block + punctuation_block(language) + tones_block() + corrections_block(language)


def cast_pool(language: str) -> list[dict]:
    """The voices a drama of this language may cast (besides the narrator), as the writer sees them: the language's own pool, best first."""
    return [{"name": v.name, "id": v.id, "gender": v.gender, "age": v.age, "character": v.character} for v in ai_config.audiodrama_settings().pool(language)]


def punctuation_block(language: str) -> str:
    """The punctuation rule of the config, as the writer reads it: the voice takes its rhythm from the marks, and the marks are the language's own (never the Arabic comma in a Latin-script text)."""
    rules = ai_config.audiodrama_settings().punctuation
    arabic = language in rules.arabic_script_languages
    return prompt("audiodrama/punctuation").format(terminal=" ".join(rules.terminal if arabic else rules.latin_terminal), comma=rules.comma if arabic else rules.latin_comma,
                                                   question=rules.question if arabic else rules.latin_question, words=rules.max_words_without_comma)


def tones_block() -> str:
    """The tone words that make a voice act the emotion (config audiodrama.audio_tags): the writer writes one of them in the « » of a line where the emotion matters, and only there."""
    cfg = ai_config.audiodrama_settings().audio_tags
    if not cfg.enabled:
        return ""
    return prompt("audiodrama/acted_tones").format(share=f"{cfg.max_share:.0%}", rows="\n".join(f"- {rule.tag}: " + ", ".join(rule.words) for rule in cfg.tones))


def with_new_cast(opening: str, new_text: str) -> tuple[str, str]:
    """A later act may bring a person the cast does not have yet: its text then starts with a "Cast" block (rows in the cast's format). Returns the opening text with those rows added to
    its cast, and the act's scenes without the block."""
    lines = new_text.splitlines()
    first = next((i for i, ln in enumerate(lines) if re.match(r"^[=\-─]{4,}\s*$", ln.strip())), len(lines))
    rows = [ln for ln in lines[:first] if ln.strip() and ln.strip().lower() != "cast"]
    if not rows:
        return opening, new_text
    head = opening.splitlines()
    cut = next(i for i, ln in enumerate(head) if re.match(r"^[=\-─]{4,}\s*$", ln.strip()))
    known = {ln.split("  ")[0].strip() for ln in head[:cut]}
    added = [r for r in rows if r.split("  ")[0].strip() not in known]
    return "\n".join(head[:cut] + added + head[cut:]), "\n".join(lines[first:])


class Staged:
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


class DramaWriter(Staged):
    async def _json(self, db, case_id, label: str, role: str, system: str, payload: dict, prefix: str | None = None, cache_key: str | None = None):
        """One JSON agent for the reviewer (its way of calling a model, booked like the writer's own calls)."""
        user = json.dumps(payload, ensure_ascii=False)
        return await self._run(label, lambda: run_agent(role, self.gen, user, system=system, prefix=prefix, cache_key=cache_key), role)

    async def native_review(self, script: Script, language: str, text: str = "", narrator_only: bool = False) -> tuple[str, dict]:
        """The reviewer reads every spoken line of the script as a native speaker and corrects what a native speaker would not say. The words in the script change in place; in the
        screenplay `text`, each changed line is replaced where its words stand unchanged. A voice that is cut off keeps its dash. There is no English source to check a drama's invented
        everyday words against: the guards are the share of changed words, digits and names, and the reviewer checks no facts without a source."""
        lines = [i for scene in script.scenes for i in scene.items if isinstance(i, Line) and (not narrator_only or script.characters[i.speaker].is_narrator)]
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
            text = replace_line(text, script, line.id, fixed)
            line.text = fixed
            record["changed"].append(line.id)
        return text, record

    async def write_acts(self, source: CaseSource, language: str, narrator_voice: dict, voices: list[dict], target_minutes: float) -> tuple[str, Script]:
        """The screenplay of the whole case, act by act, as the story plan has it: each call writes one act from the English text of that act and
        sees the end of what is written until now and the questions still open, so the riddle, the withheld names and the length follow the plan.
        The cast is made in the first act. A screenplay the program cannot read is asked for again once, with what was wrong."""
        prefix = drama_prefix(language)
        task = prompt("audiodrama/act_task")
        wpm = self.cfg.spoken_words_per_minute
        written: list[str] = []
        open_questions: list[str] = []
        scene_start = 1
        parser = ScriptParser(self.cfg)
        outline = [{"id": a.id, "title": a.plan.get("title"), "purpose": a.plan.get("purpose")} for a in source.acts]
        order = [{"id": a.id} for a in source.acts]
        done_lines = 0
        roles: list[str] = []
        for index, act in enumerate(source.acts):
            words = round(target_minutes * wpm * source.share(act))
            payload = {"language": language, "central_question": source.central_question, "last_answer": source.last_answer,
                       "withheld_names": source.withheld_names, "narrator_share_max": self.cfg.narrator_share_max, "max_role_share": self.cfg.max_role_share, "story_outline": outline, "act": act.plan,
                       "act_source": act.text, "target_words": words, "first_act": index == 0, "scene_start": scene_start, "narrator_voice": narrator_voice,
                       "voices": voices, "traits": list(TRAITS), "so_far": {"end_of_screenplay": "\n".join(written)[-self.cfg.so_far_chars:], "open_questions": open_questions}}
            key = f"audiodrama{self.case_id or ''}:acts:{language}"
            for _ in range(self.cfg.act_retries + 1):
                user = json.dumps(payload, ensure_ascii=False)
                result = await self._run(f"Drama Writer {act.id}", lambda user=user, key=key: run_agent("drama_writer", self.gen, user, system=task, prefix=prefix, cache_key=key), "drama_writer")
                try:
                    opening, scenes = with_new_cast(written[0], result.text) if index else ("", result.text)
                    parsed = parser.parse("\n".join([opening, *written[1:], scenes]) if index else scenes, language)
                    problems = act_problems(parsed, done_lines, self.cfg, words)
                    problems += name_leaks({"acts": order, "withheld_names": source.withheld_names}, f"[[ACT:{act.id}]]\n{result.text}")
                except ScriptError as e:
                    problems = [f"the text could not be read: {e}. A speaker must be written exactly as a role of the Cast, even after a name was revealed (the roles: {', '.join(roles) or 'the ones of this act'})"]
                if not problems:
                    break
                payload["your_last_text_was_refused_fix_this"] = problems
            else:
                raise DirectorError(f"act {act.id} was refused after {self.cfg.act_retries + 1} tries: {'; '.join(problems)}")
            if index:
                written[0] = opening
            written.append(scenes)
            roles = list(parsed.characters)
            done_lines = len(parsed.lines())
            scene_start += len(re.findall(r"(?m)^=+\s*$", result.text)) // 2
            open_questions = [q for q in open_questions if q not in (act.plan.get("resolved_loops") or [])] + list(act.plan.get("open_loops") or [])
        text = "\n\n".join(written)
        script = parser.parse(text, language)
        problems = drama_problems(script, self.cfg)
        if problems:
            raise DirectorError("the screenplay is not a drama: " + "; ".join(problems))
        text, _record = await self.native_review(script, language, text)
        text = self.character_forms(script, language, text)
        text, _fixed = self.fix_pronunciation(script, language, text)
        text = self.with_disclaimer(text, script, language)
        text = recast_text(text, script, assign_voices(script, self.cfg), self.cfg)
        return text, parser.parse(text, language)

    def fix_pronunciation(self, script: Script, language: str, text: str) -> tuple[str, int]:
        """Pronunciation rules by code in every line, the narrator's too (Persian: the month May is «مِی», fog stays «مه»). Returns the text and the number of lines changed."""
        if language != "fa":
            return text, 0
        changed = 0
        for line in script.lines():
            fixed, count = fix_may(line.text)
            if count:
                text = replace_line(text, script, line.id, fixed)
                line.text = fixed
                changed += 1
        return text, changed

    async def rewrite_narrator(self, script: Script, text: str, language: str) -> tuple[str, dict]:
        """One pass over the narrator's lines (not the program's first sentence): the writer tells them the way a person tells a friend, then the reviewer reads only those lines. A rewrite that loses a number
        or is far shorter or longer than the line is not taken. The facts, the names and the order stay; the other lines are untouched."""
        disclaimer = self.cfg.disclaimer.get(language)
        lines = [i for i in script.lines() if script.characters[i.speaker].is_narrator and not (disclaimer and i.text == disclaimer.text)]
        before_by_id = {i.id: i.text for i in lines}
        order = script.lines()
        payload = {"language": language, "rules": "plain spoken language, short sentences, no bookish words", "lines": [
            {"id": i.id, "text": i.text, "before": order[order.index(i) - 1].text if order.index(i) else ""} for i in lines]}
        user = json.dumps(payload, ensure_ascii=False)
        data, _res = await self._run("Drama narrator rewrite", lambda: run_agent("drama_writer", self.gen, user, system=prompt("audiodrama/narrator_task"), prefix=drama_prefix(language),
                                                                              cache_key=f"audiodrama{self.case_id or ''}:narrator:{language}", output="structured"), "drama_writer")
        record: dict[str, Any] = {"changed": [], "kept_original": {}}
        for row in (data.get("lines") if isinstance(data, dict) else None) or []:
            old, new = before_by_id.get(str(row.get("id"))), str(row.get("text") or "").strip()
            if old is None or not new or new == old:
                continue
            digits = lambda t: sorted(re.findall(r"[0-9۰-۹]+", t))      # noqa: E731
            if digits(old) != digits(new) or not 0.5 <= len(new.split()) / max(1, len(old.split())) <= 1.8:
                record["kept_original"][row["id"]] = "a number was lost or the length changed too much"
                continue
            text = replace_line(text, script, row["id"], new)
            next(i for i in script.lines() if i.id == row["id"]).text = new
            record["changed"].append(row["id"])
        text, review = await self.native_review(script, language, text, narrator_only=True)
        record["review"] = review
        return text, record

    async def revise(self, text: str, language: str, gender_of: dict[str, str] | None = None) -> tuple[str, dict]:
        """A written drama brought up to the rules of today without a new draft: the narrator told like a friend (one rewrite pass and one review pass over his lines), the pronunciation rules by code,
        the characters' spoken forms, and the cast by rank. `gender_of` gives the gender of a voice that is not in the ranking (the old cast). Returns the text and a record with the numbers before and after."""
        parser = ScriptParser(self.cfg)
        script = parser.parse(text, language)
        record: dict[str, Any] = {"narrator_before": narrator_style(script.lines(), script, self.cfg)}
        text, record["narrator_rewrite"] = await self.rewrite_narrator(script, text, language)
        script = parser.parse(text, language)
        text = self.character_forms(script, language, text)
        script = parser.parse(text, language)
        text, record["may_lines_changed"] = self.fix_pronunciation(script, language, text)
        script = parser.parse(text, language)
        given = assign_voices(script, self.cfg, gender_of)
        text = recast_text(text, script, given, self.cfg)
        script = parser.parse(text, language)
        record["narrator_after"] = narrator_style(script.lines(), script, self.cfg)
        record["cast"] = {role: next(v.name for v in self.cfg.pool(language) if v.id == voice_id) for role, voice_id in given.items()}
        return text, record

    def character_forms(self, script: Script, language: str, text: str) -> str:
        """The spoken forms of the config (Persian: "رو" for "را") in the lines of the characters; the narrator keeps his own."""
        forms = self.cfg.character_forms.get(language, [])
        for line in script.lines():
            if script.characters[line.speaker].is_narrator:
                continue
            fixed = line.text
            for form in forms:
                fixed = re.sub(rf"(?<!\S){re.escape(form.from_)}(?!\S)", form.to, fixed)
            for wrong, right in self.cfg.dialogue.foreign_marks.get(language, {}).items():
                fixed = fixed.replace(wrong, right)
            if fixed != line.text:
                text = replace_line(text, script, line.id, fixed)
                line.text = fixed
        return text

    def with_disclaimer(self, text: str, script: Script, language: str) -> str:
        """The first spoken line of the drama is the narrator's disclaimer of the config for the language (an adaptation of a real case); the program puts it in, after the review, so no
        writer or reviewer can change it."""
        notice = self.cfg.disclaimer.get(language)
        if notice is None:
            raise DirectorError(f"config audiodrama.disclaimer has no sentence for {language!r}")
        narrator = next((c.key for c in script.characters.values() if c.is_narrator), None)
        if narrator is None:
            raise DirectorError("the cast has no narrator")
        lines = text.splitlines()
        first = next(i for i, ln in enumerate(lines) if re.match(rf"^{re.escape(narrator)}\s*(?:«[^»]*»)?\s*$", ln) or any(ln.startswith(f"{r}  «") for r in script.characters))
        block = [f"{narrator}  «{notice.tone}»", f"  {notice.text}", ""]
        return "\n".join(lines[:first] + block + lines[first:])


class InteractionDirector(Staged):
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

    async def direct(self, script: Script, sounds: bool = True) -> DramaPlan:
        """The plan of the script. A plan that does not pass the planner's checks is asked for again with the problems, `director_retries` times. A drama made from scene cards has its sound in the
        cards: with `sounds` False the director plans only who speaks over whom and the traits, and its cues and sounds are not used."""
        planner = InteractionPlanner(self.cfg)
        payload = self.view(script)
        if not sounds:
            payload["no_sounds"] = True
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
            if not sounds:
                data = {**data, "cues": [], "sounds": []}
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
        kinds = {c.id: c.kind for c in script.cues()}
        for row in (data.get("sounds") or []) + [r for r in data.get("cues") or [] if r.get("kind") in ("sfx", "music")]:
            if row.get("cue_id") and row.get("prompt"):
                plan.sounds[row["cue_id"]] = SoundSpec(
                    cue_id=row["cue_id"], prompt=str(row["prompt"]), seconds=min(22.0, max(0.5, float(row.get("seconds") or 4))),
                    role="bed" if row.get("role") == "bed" else "event", until=str(row.get("until") or "scene_end"),
                    gain_db=float(row.get("gain_db", 0)), duck_db=float(row.get("duck_db", 0)),
                    kind="music" if (row.get("kind") or kinds.get(row["cue_id"])) == "music" else "sfx")
        plan.profiles = {k: v for k, v in (data.get("profiles") or {}).items() if k in script.characters and isinstance(v, dict)}
        return plan
