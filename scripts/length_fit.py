"""Condense an adapted spoken version to the film-length target (`app/audiodrama/length_fit.py`): without --run only the dry run (estimate, words to cut, no model call), with --run the new spoken version is saved
(the old one stays) and the words, estimated minutes and measured model spend are printed.
Usage: PYTHONPATH=. python scripts/length_fit.py <spoken version id> [--run] [--target-minutes M]"""

from __future__ import annotations

import argparse
import asyncio
import json

from app.audiodrama.length_fit import LengthFit
from app.db.base import SessionLocal
from app.db.models import Case, StoryVersion
from app.documentary.audio_director import latest_audio_plan
from app.documentary.blueprint import latest_blueprint


def audio_plan_of(db, version: StoryVersion) -> dict | None:
    blueprint = latest_blueprint(db, version.master_version_id)
    row = latest_audio_plan(db, blueprint.id) if blueprint else None
    return json.loads(row.plan_json) if row else None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("version", type=int)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--target-minutes", type=float)
    args = parser.parse_args()
    with SessionLocal() as db:
        version = db.get(StoryVersion, args.version)
        plan_of = audio_plan_of(db, version)
        tool = LengthFit(db, version.case_id)
        print(json.dumps({"version": version.id, "language": version.language, **tool.plan(version, plan_of)}))
        if not args.run:
            return
        case, master = db.get(Case, version.case_id), db.get(StoryVersion, version.master_version_id)
        result = asyncio.run(tool.fit(db, case, master, version, plan_of, args.target_minutes))
        print(json.dumps({"new_version": result.version.id, "words": [result.words_before, result.words_after], "minutes": [result.minutes_before, result.minutes_after], "budget_words": result.budget_words,
                          "paragraphs_changed": len(result.changed), "model_calls": result.spend.calls, "tokens": [result.spend.input_tokens, result.spend.output_tokens], "cost_eur": round(result.spend.cost_eur, 3)}))


if __name__ == "__main__":
    main()
