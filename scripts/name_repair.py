"""Correct a person's name in an adapted spoken version (`app/audiodrama/name_repair.py`) and save a new spoken version (the old one stays); no model call.
Usage: PYTHONPATH=. python scripts/name_repair.py <spoken version id> <name key in the name map> <right spelling> [--run]"""

from __future__ import annotations

import argparse
import json

from app.audiodrama.name_repair import NameRepair
from app.db.base import SessionLocal
from app.db.models import Case, StoryVersion


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("version", type=int)
    parser.add_argument("name")
    parser.add_argument("right")
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    with SessionLocal() as db:
        version = db.get(StoryVersion, args.version)
        wrong = json.loads(version.narrative_structure)["perspective"]["names"][args.name]
        tool = NameRepair(args.name, wrong, args.right)
        print(json.dumps({"version": version.id, "wrong": wrong, "paragraphs": [list(k) for k in tool.paragraphs(version)]}, ensure_ascii=False))
        if args.run:
            saved, changed = tool.repair(db, db.get(Case, version.case_id), db.get(StoryVersion, version.master_version_id), version)
            print(json.dumps({"new_version": saved.id, "changed": changed}))


if __name__ == "__main__":
    main()
