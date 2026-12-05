"""The SpokenNarrator agent: its model calls, prompts and output checks run here;
the domain rules and storage helpers stay in app.documentary.spoken."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.agents.runner import run_agent
from app.agents.spoken_review import SpokenReviewer
from app.agents.story import (
    _join_sections,
    _mark_sections,
    build_evidence_pack,
    evidence_fingerprint,
    realign_sections,
    save_story_version,
    strip_section_markers,
    structure_without_text,
)
from app.core.ai_config import ai_config
from app.db.models import Case, Contradiction, Fact, Source, StoryVersion
from app.documentary.blueprint import latest_blueprint, version_sections
from app.documentary.spoken import (
    _task_line,
    _words_minutes,
    beat_sections,
    clean_writer_output,
    has_meta_text,
    missing_anchors,
    read_aloud_metrics,
    writer_system_prompt,
)
from app.providers.generation import get_generation_provider
from app.providers.generation.base import GenerationResult
from app.services.tracking import stamp_run, track_run
from app.utils import language_quality

VERDICT_ORDER = ("newsreader", "mixed", "storyteller")


class SpokenNarrator:
    def __init__(self, resume_dir: Path | None = None):
        """resume_dir: where a finished model answer is kept (by a hash of its role, system prompt and input), so a run that stops on a
        provider error continues without paying for the answers it already has. None = every call goes to the provider."""
        self.gen = get_generation_provider()
        self.cfg = ai_config.spoken
        self.resume_dir = resume_dir
        self.narrative_style: str | None = None          # the case's, set by `create`

    def _kept(self, role: str, system: str, user: str) -> tuple[Path | None, dict | None]:
        if self.resume_dir is None:
            return None, None
        path = self.resume_dir / (hashlib.sha256(json.dumps([role, system, user], ensure_ascii=False).encode()).hexdigest() + ".json")
        return path, (json.loads(path.read_text(encoding="utf-8")) if path.exists() else None)

    @staticmethod
    def _keep(path: Path | None, res: GenerationResult, data: dict | None = None) -> None:
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"text": res.text, "model": res.model, "provider": res.provider, "data": data}, ensure_ascii=False), encoding="utf-8")

    # ------------------------------------------------------------------
    # model calls
    # ------------------------------------------------------------------

    async def _text(self, db, case_id, label, role, prefix: str, system: str, payload: dict, cache_key: str):
        """One text agent. `prefix` is the stable start of the prompt (the same for every call of the case and language, so that the provider's cache serves it), `system` the
        short task of this call, the user message the JSON input of this call."""
        user = json.dumps(payload, ensure_ascii=False)
        path, kept = self._kept(role, f"{prefix}\n\n{system}", user)
        if kept:
            return GenerationResult(text=kept["text"], model=kept["model"], provider=kept["provider"])
        with track_run(db, case_id, label, input_summary=label) as run:
            res = await run_agent(role, self.gen, user, system=system, prefix=prefix, cache_key=cache_key)
            stamp_run(run, res, role)
            run.output_summary = f"words={len(res.text.split())} cached={res.cached_tokens}"
        self._keep(path, res)
        return res

    async def _json(self, db, case_id, label, role, system: str, payload: dict, prefix: str | None = None, cache_key: str | None = None):
        user = json.dumps(payload, ensure_ascii=False)
        path, kept = self._kept(role, f"{prefix or ''}\n\n{system}", user)
        if kept:
            return kept["data"] or {}, GenerationResult(text=kept["text"], model=kept["model"], provider=kept["provider"])
        with track_run(db, case_id, label, input_summary=label) as run:
            data, res = await run_agent(role, self.gen, user, system=system, prefix=prefix, cache_key=cache_key)
            stamp_run(run, res, role)
            run.output_summary = f"cached={res.cached_tokens}"
        data = data if isinstance(data, dict) else {}
        self._keep(path, res, data)
        return data, res

    async def _write(self, db, case_id, language, source: list[dict],
                     uncertain: list[str]) -> tuple[list[dict], GenerationResult, list[str]]:
        """Whole story in one call; on lost markers chunks, then beats."""
        prefix = writer_system_prompt(language, self.narrative_style)
        key = f"{case_id}:write:{language}"
        log: list[str] = []

        async def call(beats: list[dict], before: str = ""):
            payload = {"language": language, "script": _mark_sections(beats),
                       "if_mentioned_keep_uncertain": uncertain}
            if before:
                payload["story_so_far_ends_with"] = before
            task = _task_line(language, len(beats))
            res = await self._text(db, case_id, f"Spoken Writer ({language})", "spoken_writer", prefix, task, payload, key)
            text, issues = clean_writer_output(res.text)
            if issues:
                # The model talked to us instead of telling the story:
                # ask once more, plainly.
                log.append(f"meta_output_retry_{beats[0]['id']}")
                payload["previous_answer_rejected"] = (
                    "Your previous answer contained comments, notes or a list of "
                    "changes. Output only the spoken narration this time.")
                res = await self._text(db, case_id, f"Spoken Writer ({language})", "spoken_writer", prefix, task, payload, key)
                text, _ = clean_writer_output(res.text)
            res.text = text
            return res

        size = self.cfg.write_beats_per_call or self.cfg.beats_per_call
        if not size:
            res = await call(source)
            sections, ok = realign_sections(source, res.text,
                                            allow_paragraph_fallback=False)
            if ok and [s["id"] for s in sections] == [s["id"] for s in source]:
                return sections, res, log
            log.append("markers_lost_whole_story")
            size = 6
        out: list[dict] = []
        for i in range(0, len(source), size):
            chunk = source[i:i + size]
            # Continuity: the next chunk hears how the last one ended.
            tail = " ".join(out[-1]["text"].split()[-60:]) if out else ""
            res = await call(chunk, tail)
            got, ok = realign_sections(chunk, res.text, allow_paragraph_fallback=False)
            if ok and [s["id"] for s in got] == [s["id"] for s in chunk]:
                out.extend(got)
                continue
            log.append(f"markers_lost_chunk_{chunk[0]['id']}")
            for beat in chunk:
                tail = " ".join(out[-1]["text"].split()[-60:]) if out else ""
                res = await call([beat], tail)
                got, ok = realign_sections([beat], res.text,
                                           allow_paragraph_fallback=False)
                text = got[0]["text"] if ok else strip_section_markers(res.text)
                out.append({"id": beat["id"], "text": text})
        return out, res, log

    async def _review(self, db, case_id: int, language: str, source: list[dict], spoken: list[dict],
                      previous: dict[str, dict] | None = None) -> tuple[list[dict], dict, dict]:
        """The checks of the spoken text, light: ONE pass of the reviewer over the beats of the language (`review_beats_per_call` splits it, the calls share one cached prefix), after code
        has looked at each beat for free and handed its findings over. A beat the reviewer answers `ok` is done; for one with a problem it returns the corrected text, which is taken only
        when `correction_problem` accepts it (few words changed, no digit or name touched). A beat whose text, source, house style, corrections and prompts are those of the master's last
        spoken version keeps that version's verdict (`previous`: its checks by beat id). More is configuration, off by default: repair rounds (`max_repair_iterations`: each reviews only the beats
        the last round corrected) and a last call that checks the final corrections (`review_verify`); a beat that breaks a fact after a correction then goes back to the text it had. Without
        them a taken correction counts as fixed and is marked `unverified_fix`. Returns (the beats, the check of each beat, the record of the rounds)."""
        reviewer = SpokenReviewer(self._json)
        src = {s["id"]: s["text"] for s in source}
        texts = {s["id"]: s["text"] for s in spoken}
        order = [s["id"] for s in spoken]
        record: dict[str, Any] = {"rounds": 0, "model_calls": 0, "cached": [], "corrected": {}, "kept_original": {}, "reverted": {}, "unverified_fixes": []}
        checks: dict[str, dict] = {}
        rows: dict[str, dict] = {}
        before_edit: dict[str, tuple[str, dict]] = {}       # beat -> (its text, its check) before its last correction
        for i in order:
            old = (previous or {}).get(i)
            if old and old.get("flag") == "ok" and old.get("meaning_ok") and old.get("review_hash") == reviewer.review_hash(language, src[i], texts[i]):
                checks[i] = old
                record["cached"].append(i)
        ids = [i for i in order if i not in checks]
        last_corrected: list[str] = []
        for _ in range(1 + self.cfg.max_repair_iterations):
            if not ids:
                break
            rows, calls = await reviewer.review(db, case_id, language, [{"id": i, "text": texts[i]} for i in ids], src, "review", self._hints(reviewer, language, src, texts, ids))
            record["rounds"] += 1
            record["model_calls"] += calls
            for i in ids:
                checks[i] = self._check_of(language, src[i], texts[i], rows[i])
            reverted = self._revert_broken(texts, checks, before_edit, record, ids)
            last_corrected = []
            for i in ids:
                fixed = rows[i].get("corrected")
                if not fixed or i in reverted or fixed.strip() == texts[i].strip() or record["corrected"].get(i, 0) >= self.cfg.max_repairs_per_beat:
                    continue
                problem = reviewer.correction_problem(texts[i], fixed, language, not checks[i]["meaning_ok"] or checks[i]["length"]["too_long"])
                if problem:
                    record["kept_original"][i] = problem
                    continue
                before_edit[i] = (texts[i], checks[i])
                texts[i] = fixed
                checks[i] = self._fixed_check(language, src[i], fixed, rows[i])
                record["corrected"][i] = record["corrected"].get(i, 0) + 1
                last_corrected.append(i)
            ids = last_corrected
        if last_corrected and self.cfg.review_verify:
            rows, calls = await reviewer.review(db, case_id, language, [{"id": i, "text": texts[i]} for i in last_corrected], src, "verify", self._hints(reviewer, language, src, texts, last_corrected))
            record["rounds"] += 1
            record["model_calls"] += calls
            for i in last_corrected:
                checks[i] = self._check_of(language, src[i], texts[i], rows[i])
            self._revert_broken(texts, checks, before_edit, record, last_corrected)
        for i in order:
            if i in record["cached"]:
                continue
            if checks[i].get("unverified_fix"):
                record["unverified_fixes"].append(i)
            checks[i]["flag"] = "ok" if checks[i]["meaning_ok"] and not checks[i].get("unverified_fix") and checks[i]["verdict"] == "storyteller" and not checks[i]["problems"] else "fix"
            checks[i]["review_hash"] = reviewer.review_hash(language, src[i], texts[i])
        return [{**s, "text": texts[s["id"]]} for s in spoken], checks, record

    @staticmethod
    def _previous_checks(db: Session, master_id: int, language: str) -> dict[str, dict]:
        """The checks of the beats of the master's newest spoken version in the language (by beat id): a beat that has not changed since needs no new look."""
        row = (db.query(StoryVersion)
               .filter(StoryVersion.master_version_id == master_id, StoryVersion.kind == "spoken", StoryVersion.language == language, StoryVersion.status != "archived")
               .order_by(StoryVersion.id.desc()).first())
        try:
            return json.loads(row.critic_notes or "{}")["spoken"]["per_beat"] if row else {}
        except (KeyError, TypeError, ValueError):
            return {}

    def _hints(self, reviewer: SpokenReviewer, language: str, src: dict[str, str], texts: dict[str, str], ids: list[str]) -> dict[str, dict]:
        """What code found in each beat for free (long sentences, stiff phrases, digits, a length over the limit, wording the owner corrected before): given to the reviewer next to the text."""
        return {i: reviewer.code_findings(language, texts[i], self._length(language, src[i], texts[i])) for i in ids}

    def _fixed_check(self, language: str, source_text: str, text: str, row: dict) -> dict:
        """The check of a beat after the reviewer's correction was taken and nothing has read it since: the problems it was corrected for stay on the record, and the beat counts as fixed
        (marked `unverified_fix`) until a verifying call or a repair round reads the new text."""
        clean = {**row, "ok": True, "verdict": "storyteller", "facts": {k: [] for k in row["facts"]}}
        return {**self._check_of(language, source_text, text, clean), "problems": row["problems"][:self.cfg.max_style_problems], "unverified_fix": True}

    @staticmethod
    def _revert_broken(texts: dict, checks: dict, before_edit: dict, record: dict, ids: list[str]) -> set[str]:
        """A beat the reviewer corrected earlier that now fails the fact check, while the text before the correction passed it, goes back to that text and that check. Returns the ids that went back."""
        reverted: set[str] = set()
        for i in ids:
            if i in before_edit and not checks[i]["meaning_ok"] and before_edit[i][1]["meaning_ok"]:
                texts[i], checks[i] = before_edit[i]
                record["reverted"][i] = "failed the fact check after the correction"
                reverted.add(i)
                del before_edit[i]
        return reverted

    def _check_of(self, language: str, source_text: str, text: str, row: dict) -> dict:
        """The record of one beat's check: the reviewer's row (facts, voice, problems, back-translation) and what code measures. A beat the reviewer did not return is not assumed fine,
        and neither is a beat that lost the names of its source (up to `max_missing_name_share`)."""
        meaning: dict[str, Any]
        if row.get("unchecked"):
            meaning, verdict, problems, back = {"unchecked": True}, "unrated", [], ""
            ok = False
        else:
            meaning, verdict, problems, back = {k: list(v) for k, v in row["facts"].items()}, row["verdict"], row["problems"], row["back_translation"]
            ok = not any(meaning.values())
        missing, names = missing_anchors(source_text, text, language)
        if names and len(missing) / names > self.cfg.max_missing_name_share:
            meaning["missing"] = [*meaning.get("missing", []), *missing]
            ok = False
        return {"meaning": meaning, "meaning_ok": ok, "verdict": verdict, "problems": problems[:self.cfg.max_style_problems], "back_translation": back,
                "ear": read_aloud_metrics(text, language), "length": self._length(language, source_text, text)}

    def _length(self, language: str, source_text: str, spoken_text: str) -> dict:
        """A beat told much longer than its script: how long it is against what the whole film may
        grow to (every beat within the ratio keeps the film within it)."""
        source_words = len(source_text.split())
        spoken_words = len(spoken_text.split())
        ratio = _words_minutes(spoken_text, language) / max(_words_minutes(source_text, language), 1e-6)
        return {"source_words": source_words, "spoken_words": spoken_words,
                "max_words": int(spoken_words / ratio * self.cfg.max_duration_ratio)
                if ratio else spoken_words,
                "too_long": ratio > self.cfg.max_duration_ratio}

    def _gates(self, language: str, source: list[dict], spoken: list[dict], checks: dict):
        """The gates of the whole narration: the names of the ones that fail, with the numbers they were judged on."""
        text = _join_sections(spoken)
        failures = []
        changed = sum(1 for c in checks.values() if not c["meaning_ok"])
        if changed / max(len(checks), 1) > self.cfg.max_meaning_changed_share:
            failures.append("meaning_changed")
        n = max(len(checks), 1)
        storyteller = sum(1 for c in checks.values() if c["verdict"] == "storyteller")
        if any(c["verdict"] == "newsreader" for c in checks.values()):
            failures.append("newsreader_tone")
        if storyteller / n < self.cfg.min_storyteller_share:
            failures.append("not_enough_storytelling")
        ear = read_aloud_metrics(text, language)
        if ear["long_sentence_share"] > self.cfg.max_long_sentence_share:
            failures.append("sentences_too_long")
        lq = language_quality(text, language, ai_config.language_quality_for(language))
        if not lq["pass"]:
            failures.append("language_quality")
        if ear["digits"]:
            failures.append("digits_left")
        if re.search(r"https?://|www\.", text) or has_meta_text(text):
            failures.append("output_purity")
        ratio = _words_minutes(text, language) / max(
            _words_minutes(_join_sections(source), language), 1e-6)
        if not (self.cfg.min_duration_ratio <= ratio <= self.cfg.max_duration_ratio):
            failures.append("duration_out_of_range")
        return failures, text, ear, lq, ratio, storyteller, n

    # ------------------------------------------------------------------
    # public
    # ------------------------------------------------------------------

    async def create(self, db: Session, case: Case, master: StoryVersion,
                     language: str, beat_ids: set[str] | None = None,
                     pilot_seconds: float | None = None) -> StoryVersion:
        if language not in self.cfg.languages:
            raise ValueError(f"Language {language!r} is not configured for spoken narration.")
        self.narrative_style = case.narrative_style
        row = latest_blueprint(db, master.id)
        if not row or row.status == "invalid" or (
            row.story_text_hash and row.story_text_hash != master.text_hash
        ):
            raise RuntimeError(
                "This story needs a valid editorial blueprint for its current "
                "text first (POST …/blueprint)."
            )
        blueprint = json.loads(row.blueprint_json or "{}")
        source = beat_sections(version_sections(master), blueprint)
        if beat_ids:
            source = [section for section in source if section["id"] in beat_ids]
        if not source:
            raise RuntimeError("The selected pilot has no story beats to narrate.")
        pack = build_evidence_pack(
            db.query(Fact).filter(Fact.case_id == case.id).all(),
            db.query(Contradiction).filter(Contradiction.case_id == case.id).all(),
            db.query(Source).filter(Source.case_id == case.id).all(),
        )
        if row.evidence_fingerprint and row.evidence_fingerprint != evidence_fingerprint(pack):
            raise RuntimeError(
                "Research changed after the blueprint was made; regenerate the "
                "story and its blueprint first."
            )
        uncertain = [f["claim"] for f in pack["disputed_facts"]]

        spoken, writer_res, write_log = await self._write(
            db, case.id, language, source, uncertain)
        written = {s["id"]: s["text"] for s in spoken}
        spoken, checks, review = await self._review(db, case.id, language, source, spoken, self._previous_checks(db, master.id, language))
        review["changed"] = [s["id"] for s in spoken if s["text"] != written[s["id"]]]
        failures, text, ear, lq, ratio, storyteller, n = self._gates(language, source, spoken, checks)
        meaning_ok = sum(1 for c in checks.values() if c["meaning_ok"])
        critique = {
            "quality_gates": {"pass": not failures, "failures": failures},
            "spoken": {
                "language": language, "overall": next((v for v in VERDICT_ORDER if any(c["verdict"] == v for c in checks.values())), None), "notes": "",
                "storyteller_beats": storyteller, "beats": n,
                "meaning_ok_beats": meaning_ok, "duration_ratio": round(ratio, 3),
                "repair_iterations": max(review["rounds"] - 1, 0), "write_log": write_log, "review": review,
                "language_quality": lq,
                "ear": {k: v for k, v in ear.items() if k != "long_sentences"}
                | {"long_sentences": ear["long_sentences"][:20]},
                "per_beat": checks,
            },
        }
        try:
            plan = structure_without_text(json.loads(master.narrative_structure or "{}"))
        except (ValueError, TypeError):
            plan = {}
        version = save_story_version(
            db, case, plan, spoken, text, 0.0, None, "not_evaluated", critique,
            language, writer_res, kind="spoken",
            writer_prompt="documentary/spoken/writer_system_prompt",
            master_version_id=master.id,
            native_quality_score=round(100 * storyteller / n, 1),
            semantic_consistency_score=round(100 * meaning_ok / n, 1),
            factual_consistency_score=round(meaning_ok / n, 3),
            extra_structure={
                "blueprint_id": row.id, "source_version_id": master.id,
                "beat_sections": True,
                "pilot_seconds": pilot_seconds,
                "pilot_beat_ids": sorted(beat_ids) if beat_ids else None,
                "evidence_fingerprint": row.evidence_fingerprint,
            },
        )
        return version
