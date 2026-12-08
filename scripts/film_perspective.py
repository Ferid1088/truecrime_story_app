"""Give a case's spoken version its first-person turns (the multi-perspective mode of a production film) outside a job, to look at the result before a film is made. `--dry` plans and prints the turns and the checks'
findings and saves nothing; without it the new spoken version is saved (the film job takes the newest spoken version of the language).

    PYTHONPATH=. .venv/bin/python scripts/film_perspective.py --case 448 --language en [--dry]
"""

from __future__ import annotations

import argparse
import asyncio
import json

from app.agents.story import _paragraphs, stored_sections
from app.audiodrama.film_perspective import FilmPerspective
from app.db.base import SessionLocal
from app.db.models import Case, StoryVersion
from app.documentary.jobs import latest_spoken


async def main(args) -> None:
    with SessionLocal() as db:
        case = db.get(Case, args.case)
        master = db.query(StoryVersion).filter(StoryVersion.case_id == args.case, StoryVersion.kind == "final", StoryVersion.language == "en").order_by(StoryVersion.id.desc()).first()
        spoken = latest_spoken(db, master, args.language)
        if spoken is None:
            raise SystemExit("the case has no spoken version in this language")
        fp = FilmPerspective(db, args.case)
        if args.dry:
            sections = stored_sections(spoken)
            fp.culprits, fp.beat_acts = fp._poirot(db, case, json.loads(spoken.narrative_structure or "{}"))
            paras = {s["id"]: _paragraphs(s["text"]) for s in sections}
            roles, turns, open_findings = await fp._plan(sections, paras, args.language)
            print(json.dumps({"roles": roles, "turns": [t.__dict__ for t in turns], "open_findings": open_findings}, ensure_ascii=False, indent=1))
            return
        new = await fp.apply(db, case, master, spoken, args.language)
        meta = json.loads(new.narrative_structure).get("perspective") or {}
        print(f"spoken version {new.id} (from {spoken.id}): {meta.get('turns', 0)} turns, roles {list(meta.get('roles') or {})}, open findings {len(meta.get('open_findings') or [])}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--case", type=int, required=True)
    p.add_argument("--language", default="en")
    p.add_argument("--dry", action="store_true")
    asyncio.run(main(p.parse_args()))
