"""A dry preview of a case's English film title, film cover text and YouTube description under the owner's title rules (name rule, discouraged words, betrayal angles; docs/title_cover_playbook.md).

It reads the case's stored data (record, research, approved English final story) and asks the models the same writer and judge the Title Review gate uses; it writes NOTHING: no title candidate, no cover
proposal, no description draft, no theme verdict, no approval change. The main session runs it per older case to refresh titles under the new rules; the owner's Title Review still decides what is kept.
The cost of its requests is returned as the provider reports it (else the configured token price; None when neither is known)."""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.agents.runner import run_agent
from app.core.ai_config import ai_config
from app.covers import compose as C
from app.covers import text_gate as TG
from app.covers import theme_gate as TH
from app.covers import title_rules as TR
from app.db.models import Case
from app.naming import gates as G
from app.naming.context import build_context
from app.shortform.pack import _usage

LANGUAGE = "en"


class _Metered:
    """The generation provider with the usage of every structured request it answered (what the provider reported, never invented)."""

    def __init__(self, gen):
        self._gen, self.usage = gen, []

    async def generate_structured(self, *args, **kwargs):
        data, result = await self._gen.generate_structured(*args, **kwargs)
        self.usage.append(_usage(result))
        return data, result

    def __getattr__(self, name):
        return getattr(self._gen, name)

    def cost(self) -> dict:
        known = [u["cost_eur"] for u in self.usage if u["cost_eur"] is not None]
        return {"requests": len(self.usage), "input_tokens": sum(u["input_tokens"] or 0 for u in self.usage), "output_tokens": sum(u["output_tokens"] or 0 for u in self.usage),
                "cost_eur": round(sum(known), 4) if len(known) == len(self.usage) else None, "unpriced_requests": len(self.usage) - len(known)}


def _checked(ctx: dict, kind: str, text: str) -> list[str]:
    """What code finds against one text: the discouraged words, the title gates (film title), the cover text's word limits."""
    found = [reason for reason in (TR.refusal(text, LANGUAGE),) if reason]
    if kind == "film_title" and (gate := G.run_gates(text, LANGUAGE, ctx, {})):
        found.append(gate)
    if kind == "cover_text":
        found += C.title_issues(text)
    return found


async def _write(case: Case, gen, rule: dict, story: str, kind: str, others: list[str]) -> str:
    payload = {"language": LANGUAGE, "kind": kind, "story": story, "owner_direction": TH.direction(case.id), "name_rule": rule, "discouraged_words": TR.discouraged_words(LANGUAGE),
               "refused_text": "", "reason": "there is no text here yet: write one", "limits": TG._limits(kind), "other_texts": others}
    data, _ = await run_agent("texts_theme_writer", gen, json.dumps(payload, ensure_ascii=False))
    raw = str((data or {}).get("text") or "")
    return "\n\n".join(" ".join(p.split()) for p in raw.splitlines() if p.strip()) if kind == "description" else " ".join(raw.split())


async def preview(db: Session, case: Case, gen, *, title_candidates: int = 5) -> dict:
    """{film_title, film_cover_text, description, film_title_candidates, verdicts, name_rule, usage, saved: False}: `title_candidates` film titles (the first that passes the code checks and the theme
    judge is `film_title`, else None), one cover text and one description, each with the code check and the judge's verdict. Nothing is saved."""
    gen = _Metered(gen)
    rule, story, ctx = TR.name_rule(db, case), TH.story_of(db, case), build_context(db, case)
    titles: list[str] = []
    for _ in range(title_candidates):
        titles.append(await _write(case, gen, rule, story, "film_title", titles))
    cover = await _write(case, gen, rule, story, "cover_text", titles)
    description = await _write(case, gen, rule, story, "description", [cover, *titles])
    texts = [*({"id": f"film_title:{i}", "kind": "film_title", "text": t} for i, t in enumerate(titles)), {"id": "cover_text:film", "kind": "cover_text", "text": cover},
             {"id": "description:film", "kind": "description", "text": description}]
    data, _ = await run_agent("texts_theme_judge", gen, json.dumps({"language": LANGUAGE, "story": story, "owner_direction": TH.direction(case.id), "name_rule": rule, "texts": texts}, ensure_ascii=False))
    judged = {str(v.get("id")): v for v in (data or {}).get("verdicts") or [] if isinstance(v, dict)}
    verdicts = {t["id"]: {"text": t["text"], "code": _checked(ctx, t["kind"], t["text"]), "judge": judged.get(t["id"], {"ok": None, "why": "no verdict"})} for t in texts}
    passing = next((t for i, t in enumerate(titles) if not verdicts[f"film_title:{i}"]["code"] and verdicts[f"film_title:{i}"]["judge"].get("ok") is True), None)
    return {"film_title": passing, "film_cover_text": cover, "description": description, "film_title_candidates": titles, "verdicts": verdicts, "name_rule": rule,
            "usage": {**gen.cost(), "usd_to_eur": ai_config.budget.usd_to_eur}, "saved": False}
