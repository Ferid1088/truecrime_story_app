"""Dry preview of the English film title, film cover text and YouTube description of cases under the owner's title rules. Writes nothing to the database.

    PYTHONPATH=. .venv/bin/python scripts/title_preview.py 12 17 [--repair-rounds 2] > preview.json
"""

from __future__ import annotations

import asyncio
import json
import sys

from app.covers import title_preview
from app.db.base import SessionLocal
from app.db.models import Case
from app.naming.api import _gen


async def main(case_ids: list[int], rounds: int) -> dict:
    gen, out = _gen(), {}
    with SessionLocal() as db:
        for case_id in case_ids:
            case = db.get(Case, case_id)
            out[case_id] = await title_preview.preview(db, case, gen, repair_rounds=rounds) if case is not None else {"error": "no such case"}
            db.rollback()
    return out


if __name__ == "__main__":
    args = sys.argv[1:]
    rounds = int(args.pop(args.index("--repair-rounds") + 1)) if "--repair-rounds" in args else 1
    print(json.dumps(asyncio.run(main([int(a) for a in args if a != "--repair-rounds"], rounds)), ensure_ascii=False, indent=1))
