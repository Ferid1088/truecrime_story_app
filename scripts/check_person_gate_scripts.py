"""Read-only: apply the person gate (the victim from act 2, the culprits from act 6) to finished production scripts and print every picture or clip that shows a
person before the film names them. Usage: check_person_gate_scripts.py SCRIPT_ID [SCRIPT_ID ...]. Exit code 1 when any script breaks the gate."""

from __future__ import annotations

import json
import sys

from app.db.base import SessionLocal
from app.db.models import Case, ProductionScript, StoryVersion, VisualAsset, VisualPlan
from app.documentary import names as NS
from app.documentary.visual_selection.gates import PersonGate, person_gate_problems
from app.documentary.voice_render import VoiceRenderer


def check(db, script_id: int) -> list[str]:
    row = db.get(ProductionScript, script_id)
    version = db.get(StoryVersion, row.story_version_id)
    plan = db.get(VisualPlan, row.visual_plan_id)
    manifest = json.loads((VoiceRenderer().out_dir(row.case_id, version.language, version.id) / "manifest.json").read_text(encoding="utf-8"))
    assets = {a.asset_code: a for a in db.query(VisualAsset).filter(VisualAsset.case_id == row.case_id)}
    entities = json.loads(plan.requirements_json or "{}").get("entities") or []
    gate = PersonGate.for_film(db, db.get(Case, row.case_id), manifest["timeline"].get("sentences") or [], entities, NS.load(db, row.case_id, version.language))
    return person_gate_problems(json.loads(row.script_json)["shots"], assets, gate)


def main(ids: list[str]) -> int:
    broken = 0
    with SessionLocal() as db:
        for script_id in map(int, ids):
            problems = check(db, script_id)
            broken += bool(problems)
            print(f"script {script_id}: {'OK' if not problems else 'BLOCKED'}")
            for line in problems:
                print("  " + line)
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
