"""The light flow of the checks of a spoken text (owner decision 2026-12-05: the quality comes from the writer, not from many checks). Code looks first and costs nothing (stiff phrases,
digits left, long sentences, a beat told too long, the wording the owner has corrected before) and hands what it found to the reviewer. The reviewer (role spoken_reviewer, premium) reads
the beats of a language in ONE pass and answers tiny: a beat without a problem is just `ok`; a beat with one gets its verdict, the exact wrong words and the corrected text. A last
verifying call, repair rounds and the English back-translation are config switches, off by default. Every call of a case and language shares one stable prefix (rules, the owner's
corrections, the source beats), so the provider's prompt cache serves them. A corrected beat is taken only when `correction_problem` accepts it."""

from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Callable

from app.core.ai_config import ai_config
from app.core.concurrency import gather_limited
from app.core.prompts import prompt
from app.documentary.native import corrections_version, known_wrong, review_prefix, reviewer_task
from app.documentary.spoken import STYLE_GUIDES, edit_problem, read_aloud_metrics

FACT_TYPES = {"fact_missing": "missing", "fact_added": "added", "fact_changed": "changed", "fact_certainty": "certainty"}
FACT_KEYS = tuple(FACT_TYPES.values())
VERDICTS = ("storyteller", "mixed", "newsreader")
ROLE = "spoken_reviewer"
# (db, case_id, label, role, system, payload, prefix=, cache_key=) -> (data, result): the caller's way of running one JSON agent
JsonCall = Callable[..., Awaitable[tuple[dict, object]]]


class SpokenReviewer:
    def __init__(self, call_json: JsonCall):
        self.call_json = call_json
        self.cfg = ai_config.spoken

    @staticmethod
    def code_findings(language: str, text: str, length: dict | None = None) -> dict:
        """What code finds in a beat without a model, for the reviewer to fix: long sentences, stiff or report phrases, digits left in the text, a length over the limit, and the wording
        the owner has corrected before (with what a native says instead). Empty for a beat code has nothing to say about."""
        ear = read_aloud_metrics(text, language)
        row = {"long_sentences": ear["long_sentences"][:3], "stiff_phrases": ear["stiff_phrases"], "digits_left": ear["digits"],
               "too_long_tell_it_in_at_most_words": length["max_words"] if length and length["too_long"] else None,
               "corrected_before_by_the_owner": [{"wrong": k["quote"], "native_says": k["native_says"], "type": k["type"]} for k in known_wrong(language, text)]}
        return {k: v for k, v in row.items() if v}

    @staticmethod
    def review_hash(language: str, source_text: str, text: str) -> str:
        """What a verdict about a beat depends on: the beat, its source, the house style, the owner's corrections of the language, the prompts and the reviewer's model. A beat with the same
        hash needs no new look."""
        cfg = ai_config.spoken
        parts = [text, source_text, STYLE_GUIDES.get(language, ""), corrections_version(language), prompt("documentary/spoken/review_shared"), prompt("documentary/spoken/reviewer_task"),
                 ai_config.model_for(ROLE), str(cfg.review_back_translation)]
        return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:20]

    async def review(self, db, case_id: int | None, language: str, beats: list[dict], source: dict[str, str] | None, mode: str,
                     hints: dict[str, dict] | None = None, cache_scope: str | None = None) -> tuple[dict[str, dict], int]:
        """(the reviewer's rows for the beats ({"id", "text"}) by beat id, the number of model calls): {"ok", "verdict", "problems", "facts", "back_translation", "corrected"} ("corrected"
        None = nothing to fix, always None in mode "verify"). A beat the reviewer did not return has {"unchecked": True}. `hints` are the code's findings per beat."""
        if not beats:
            return {}, 0
        size = self.cfg.review_beats_per_call or len(beats)
        chunks = [beats[i:i + size] for i in range(0, len(beats), size)]
        prefix = review_prefix(language, source)
        system = reviewer_task(language, mode)
        key = f"{cache_scope or case_id}:review:{language}"

        def payload(chunk):
            return {"language": language, "beats": [
                {"beat_id": b["id"], "text": b["text"], **({"code_findings": hints[b["id"]]} if hints and hints.get(b["id"]) else {})} for b in chunk]}

        results = await gather_limited(None, [
            self.call_json(db, case_id, f"Spoken reviewer ({language}, {mode})", ROLE, system, payload(chunk), prefix=prefix, cache_key=key) for chunk in chunks])
        rows: dict[str, dict] = {b["id"]: {"unchecked": True} for b in beats}
        for data, _res in results:
            for row in data.get("beats") or []:
                if isinstance(row, dict) and str(row.get("beat_id")) in rows:
                    rows[str(row["beat_id"])] = self._row(row, mode)
        return rows, len(chunks)

    @staticmethod
    def _row(row: dict, mode: str) -> dict:
        problems = [{"type": str(p.get("type") or ""), "quote": str(p.get("quote") or ""), "why": ""} for p in row.get("problems") or [] if isinstance(p, dict)]
        ok = row.get("ok") is True and not problems
        corrected = row.get("corrected")
        return {"ok": ok, "verdict": "storyteller" if ok else (row.get("verdict") if row.get("verdict") in VERDICTS else "unrated"), "problems": problems,
                "facts": {k: [p["quote"] for p in problems if FACT_TYPES.get(p["type"]) == k and p["quote"]] for k in FACT_KEYS},
                "back_translation": str(row.get("back_translation") or ""),
                "corrected": corrected if mode == "review" and isinstance(corrected, str) and corrected.strip() else None}

    @staticmethod
    def correction_problem(before: str, after: str, language: str, big_fix: bool) -> str | None:
        """Why a corrected beat is not taken (None = it is). A beat with a fact problem or one told too long may change more words (`review_fact_fix_max_changed_share`)."""
        cfg = ai_config.spoken
        share = cfg.review_fact_fix_max_changed_share if big_fix else cfg.review_max_changed_share
        return edit_problem(before, after, language, share, cfg.review_min_changed_words)
