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
from app.core.prompts import prompt
from app.db.models import Case
from app.naming import gates as G
from app.naming.context import build_context
from app.shortform.pack import _usage
from app.tags import dossier as TD
from app.tags import generator as TGEN
from app.tags import validate as TV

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


def _checked(case: Case, ctx: dict, kind: str, text: str) -> list[str]:
    """What code finds against one text: the discouraged words, the title gates (film title), the cover text's word limits."""
    found = [reason for reason in (TR.refusal(text, LANGUAGE),) if reason]
    if kind == "film_title" and (gate := G.run_gates(text, LANGUAGE, ctx, {})):
        found.append(gate)
    elif kind != "film_title" and (gate := G.gate_epistemic(text, LANGUAGE, ctx)):
        found.append(gate)
    if kind == "cover_text":
        found += [*C.title_issues(text), *filter(None, [TR.cover_refusal(text, case)])]
    return found


async def _write(case: Case, gen, rule: dict, story: str, kind: str, others: list[str], refused: str = "", reason: str = "") -> str:
    """One text; with `refused` and `reason` the rewrite of a text the checks refused (the way `TH.rewrite` is asked in the gate)."""
    payload = {"language": LANGUAGE, "kind": kind, "story": story, "owner_direction": TH.direction(case.id), "name_rule": rule, "discouraged_words": TR.discouraged_words(LANGUAGE),
               "refused_text": refused, "reason": reason or "there is no text here yet: write one", "limits": TG._limits(kind, LANGUAGE), "other_texts": others}
    data, _ = await run_agent("texts_theme_writer", gen, json.dumps(payload, ensure_ascii=False))
    raw = str((data or {}).get("text") or "")
    return "\n\n".join(" ".join(p.split()) for p in raw.splitlines() if p.strip()) if kind == "description" else " ".join(raw.split())


async def _judge(case: Case, gen, rule: dict, story: str, texts: list[dict]) -> dict[str, dict]:
    data, _ = await run_agent("texts_theme_judge", gen, json.dumps({"language": LANGUAGE, "story": story, "owner_direction": TH.direction(case.id), "name_rule": rule, "texts": texts}, ensure_ascii=False))
    return {str(v.get("id")): v for v in (data or {}).get("verdicts") or [] if isinstance(v, dict)}


async def _tags(db: Session, case: Case, gen) -> dict:
    """The English YouTube tags of the case under the owner's rules, parsed, repaired, trimmed to the 500-character limit (config tags.max_chars) and checked (discouraged words included); not stored."""
    cfg = ai_config.tags_settings()
    dossier = TD.build(db, case, LANGUAGE)
    view = {**TD.model_view(dossier, None, json.loads(prompt("tags/reference_examples"))), **TD.rule_view(db, case, LANGUAGE)}
    raw, _ = await run_agent("tag_generator", gen, json.dumps(view, ensure_ascii=False))
    tags, warnings, structure = TGEN.parse(raw, dossier)
    tags, fixes = TV.repair(tags)
    tags, trimmed = TV.trim_to_fit(tags, cfg.max_chars)
    report = TV.check(tags, dossier, cfg)
    return {"tags": [t.text for t in tags], "char_count": report["char_count"], "ok": report["ok"] and not structure, "issues": report["issues"], "warnings": warnings, "fixes": [*fixes, *trimmed], "structure": structure}


async def preview(db: Session, case: Case, gen, *, title_candidates: int = 5, repair_rounds: int = 1) -> dict:
    """{film_title, film_cover_text, description, tags, film_title_candidates, verdicts, name_rule, usage, saved: False}: `title_candidates` film titles, one cover text (never a name) and one description,
    each checked by code and judged. A text the code or the judge refuses is written again `repair_rounds` times with the reason (as the gate does) and judged again. `film_title` is the first candidate
    that passes both, else None. Nothing is saved."""
    gen = _Metered(gen)
    rule, story, ctx = TR.name_rule(db, case), TH.story_of(db, case), build_context(db, case)
    titles: list[str] = []
    for _ in range(title_candidates):
        titles.append(await _write(case, gen, rule, story, "film_title", titles))
    cover = await _write(case, gen, rule, story, "cover_text", titles)
    description = await _write(case, gen, rule, story, "description", [cover, *titles])
    tags = await _tags(db, case, gen)
    texts = [*({"id": f"film_title:{i}", "kind": "film_title", "text": t} for i, t in enumerate(titles)), {"id": "cover_text:film", "kind": "cover_text", "text": cover},
             {"id": "description:film", "kind": "description", "text": description}]
    judged = await _judge(case, gen, rule, story, texts)
    for _ in range(repair_rounds):
        failing = [t for t in texts if _checked(case, ctx, t["kind"], t["text"]) or judged.get(t["id"], {}).get("ok") is not True]
        for t in failing:
            why = "; ".join([*_checked(case, ctx, t["kind"], t["text"]), str(judged.get(t["id"], {}).get("why") or "")]).strip("; ")
            t["text"] = await _write(case, gen, rule, story, t["kind"], [x["text"] for x in texts if x is not t], t["text"], why)
        if failing:
            judged.update(await _judge(case, gen, rule, story, failing))
    verdicts = {t["id"]: {"text": t["text"], "code": _checked(case, ctx, t["kind"], t["text"]), "judge": judged.get(t["id"], {"ok": None, "why": "no verdict"})} for t in texts}
    titles = [t["text"] for t in texts if t["kind"] == "film_title"]
    passing = next((t["text"] for t in texts if t["kind"] == "film_title" and not verdicts[t["id"]]["code"] and verdicts[t["id"]]["judge"].get("ok") is True), None)
    return {"film_title": passing, "film_cover_text": texts[-2]["text"], "description": texts[-1]["text"], "film_title_candidates": titles, "tags": tags, "verdicts": verdicts, "name_rule": rule,
            "usage": {**gen.cost(), "usd_to_eur": ai_config.budget.usd_to_eur}, "saved": False}
