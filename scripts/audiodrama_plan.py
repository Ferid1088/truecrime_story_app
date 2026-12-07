"""The Director's plan of a case's audio drama (cast plan, scene cards, plan review) and what it shows: the cast, the cards with their tiers and runtimes, the voice allocation, the review result.

    PYTHONPATH=. .venv/bin/python scripts/audiodrama_plan.py --case 448 --plan 19 --language fa --work data/audiodrama/test2
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path

from app.audiodrama.critic import OwnerProxyCritic
from app.audiodrama.director import Director
from app.audiodrama.plan_review import HARD
from app.audiodrama.source import case_source
from app.core.ai_config import ai_config
from app.db.base import SessionLocal


def report(result, cfg) -> None:
    wps = cfg.drama.words_per_second
    print("CAST PLAN")
    for r in result.cast.roles:
        voice = result.casting.voices.get(r.role)
        print(f"  {r.role} [{r.kind}] {r.gender}/{r.age_band} {r.function} intro {r.introduction.method} by {r.introduction.by}: {r.introduction.line}  -> {voice.name if voice else 'UNRESOLVED ' + result.casting.unresolved.get(r.role, '')}")
    for w in result.cast.warnings:
        print("  warning:", w)
    print("CARDS")
    total = 0.0
    for c in result.cards:
        seconds = c.seconds(wps)
        total += seconds
        print(f"  {c.id} tier {c.tier} {c.function:13s} {c.location or '-':16s} {c.time_layer:7s} {c.phase:12s} {seconds:5.0f}s people {c.speaking} anchors {len(c.anchors)} end {c.ending_type} in {c.transition_in}/{c.motif}  | {c.title}")
    print(f"  tiers {dict(Counter(c.tier for c in result.cards))}; {len(result.cards)} cards, sum {total / 60:.1f} min (soft target {cfg.drama.target_minutes:g} min, no gate)")
    print("REVIEW findings after", result.rounds, "fix rounds:", [str(f) for f in result.findings] or "none")


async def main(args) -> None:
    cfg = ai_config.audiodrama_settings()
    work = Path(args.work)
    with SessionLocal() as db:
        source = case_source(db, args.case, args.plan)
        if args.acts:
            source = replace(source, acts=source.acts[:args.acts])
        critic = OwnerProxyCritic(db, args.case)
        critic.mode = args.mode
        director = Director(db, args.case, critic=critic)
        director.mode = args.mode
        result = await director.plan(source, args.language, checkpoint=work)
    result.save(work)
    report(result, cfg)
    (work / "plan_review.json").write_text(json.dumps([str(f) for f in result.findings], ensure_ascii=False, indent=1), encoding="utf-8")
    assert not [f for f in result.findings if f.severity == HARD]


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--case", type=int, required=True)
    p.add_argument("--plan", type=int)
    p.add_argument("--language", default="fa")
    p.add_argument("--mode", default="", choices=["", "multiperspective"])
    p.add_argument("--work", required=True)
    p.add_argument("--acts", type=int, help="plan only the first N acts (a short test of the first minutes)")
    sys.exit(asyncio.run(main(p.parse_args())) or 0)
