"""The one reviewer of a spoken text (owner decision 2026-12-05): a single call per language and round answers every check at once, in separate fields (facts against the
script, the voice, the literal English back-translation, the problems a native editor names, and the corrected beat). The checks that cost nothing stay in code: a corrected beat
is taken only when `edit_problem` accepts it. The calls share one stable prefix per case and language (instructions, the owner's corrections, the source beats), so the
provider's prompt cache serves every round."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from app.core.ai_config import ai_config
from app.core.concurrency import gather_limited
from app.core.prompts import prompt
from app.documentary.native import reviewer_prefix
from app.documentary.spoken import edit_problem

FACT_KEYS = ("missing", "added", "changed", "certainty")
VERDICTS = ("storyteller", "mixed", "newsreader")
# (db, case_id, label, role, system, payload, prefix=, cache_key=) -> (data, result): the caller's way of running one JSON agent
JsonCall = Callable[..., Awaitable[tuple[dict, object]]]


class SpokenReviewer:
    def __init__(self, call_json: JsonCall):
        self.call_json = call_json
        self.cfg = ai_config.spoken

    async def review(self, db, case_id: int | None, language: str, beats: list[dict], source: dict[str, str] | None, mode: str,
                     findings: dict[str, dict] | None = None, cache_scope: str | None = None) -> tuple[dict[str, dict], int]:
        """(the reviewer's rows for the beats ({"id", "text"}) by beat id, the number of model calls): verdict, back_translation, facts, problems and, in mode "review", the corrected text
        (None = nothing to fix). A beat the reviewer did not return has {"unchecked": True}. `findings` are the code's measurements per beat, given to the reviewer next to the text."""
        size = self.cfg.review_beats_per_call or len(beats) or 1
        chunks = [beats[i:i + size] for i in range(0, len(beats), size)]
        prefix = reviewer_prefix(language, source)
        system = prompt("documentary/spoken/reviewer_task").format(mode=mode)
        key = f"{cache_scope or case_id}:review:{language}"

        def payload(chunk):
            return {"language": language, "mode": mode, "beats": [
                {"beat_id": b["id"], "text": b["text"], **({"findings": findings[b["id"]]} if findings and findings.get(b["id"]) else {})} for b in chunk]}

        results = await gather_limited(None, [
            self.call_json(db, case_id, f"Spoken reviewer ({language}, {mode})", "spoken_reviewer", system, payload(chunk), prefix=prefix, cache_key=key)
            for chunk in chunks])
        rows: dict[str, dict] = {b["id"]: {"unchecked": True} for b in beats}
        for data, _res in results:
            for row in data.get("beats") or []:
                if isinstance(row, dict) and str(row.get("beat_id")) in rows:
                    rows[str(row["beat_id"])] = self._row(row, mode)
        return rows, len(chunks)

    def _row(self, row: dict, mode: str) -> dict:
        facts = row.get("facts") if isinstance(row.get("facts"), dict) else {}
        problems = [{k: str(p.get(k) or "") for k in ("type", "quote", "why")} for p in row.get("problems") or [] if isinstance(p, dict)]
        corrected = row.get("corrected")
        return {"verdict": row.get("verdict") if row.get("verdict") in VERDICTS else "unrated",
                "back_translation": str(row.get("back_translation") or ""),
                "facts": {k: [str(x) for x in facts.get(k) or [] if str(x).strip()] for k in FACT_KEYS},
                "problems": problems,
                "corrected": corrected if mode == "review" and isinstance(corrected, str) and corrected.strip() else None}

    @staticmethod
    def correction_problem(before: str, after: str, language: str, big_fix: bool) -> str | None:
        """Why a corrected beat is not taken (None = it is). A beat with a fact problem or one told too long may change more words (`review_fact_fix_max_changed_share`)."""
        cfg = ai_config.spoken
        share = cfg.review_fact_fix_max_changed_share if big_fix else cfg.review_max_changed_share
        return edit_problem(before, after, language, share, cfg.review_min_changed_words)
