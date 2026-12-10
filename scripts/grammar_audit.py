"""Read-only grammar audit of spoken versions: what a native proofreader finds wrong in the text, with counts by problem type and examples. Nothing is saved; the provider calls are not booked in the case ledger.

    PYTHONPATH=. .venv/bin/python scripts/grammar_audit.py 1616 1617 --examples 5 [--json out.json]
"""

from __future__ import annotations

import argparse
import asyncio
import json
from collections import Counter

from app.audiodrama.grammar_review import GrammarReviewer
from app.db.base import SessionLocal
from app.db.models import StoryVersion


async def audit(db, version_id: int):
    version = db.get(StoryVersion, version_id)
    if version is None or version.kind != "spoken":
        raise SystemExit(f"{version_id} is no spoken version")
    return version, await GrammarReviewer(None, version.case_id).review_version(version)


def show(version, report, examples: int) -> dict:
    by_type = Counter(f.problem_type for f in report.findings)
    print(f"\n== version {version.id} case {version.case_id} language {version.language}: {len(report.findings)} findings, {len(report.rejected)} rejected, {report.calls} calls, cost EUR {report.cost_eur:.4f} ({report.input_tokens} in, {report.output_tokens} out tokens)")
    print("   by type:", dict(by_type.most_common()))
    for f in sorted(report.findings, key=lambda x: -x.confidence)[:examples]:
        print(f"   [{f.key}] {f.problem_type} ({f.confidence:.2f}): «{f.original}» -> «{f.corrected}»  {f.why}")
    return {"version": version.id, "language": version.language, "by_type": dict(by_type), "calls": report.calls, "cost_eur": report.cost_eur,
            "findings": [vars(f) for f in report.findings], "rejected": [{"row": r, "why": w} for r, w in report.rejected]}


async def main(ids: list[int], examples: int, out: str | None) -> None:
    with SessionLocal() as db:
        results = []
        for version_id in ids:
            version, report = await audit(db, version_id)
            results.append(show(version, report, examples))
    print(f"\ntotal cost EUR {sum(r['cost_eur'] for r in results):.4f}")
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(results, fh, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("versions", nargs="+", type=int)
    parser.add_argument("--examples", type=int, default=5)
    parser.add_argument("--json")
    args = parser.parse_args()
    asyncio.run(main(args.versions, args.examples, args.json))
