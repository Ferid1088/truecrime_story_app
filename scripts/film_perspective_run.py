"""Runs the film perspective stage on a case's spoken version without people (the version a spoken version was made from) into a NEW spoken version, and reports the share the people tell, the turns,
the people and the words per person, and samples. The disclosure is put in first and the gates run over the result."""

from __future__ import annotations

import argparse
import asyncio
import json

from app.agents.story import _paragraphs, stored_sections
from app.audiodrama.film_perspective import FilmPerspective, speakers_of
from app.db.base import SessionLocal
from app.db.models import Case, StoryVersion
from app.documentary import film_integrity


async def main(args) -> None:
    with SessionLocal() as db:
        case = db.get(Case, args.case)
        base = db.get(StoryVersion, args.base)
        master = db.get(StoryVersion, base.master_version_id)
        start = film_integrity.ensure_disclosure(db, case, master, base, base.language)
        try:
            done = await FilmPerspective(db, case.id).apply(db, case, master, start, base.language)
        finally:
            if start.id != base.id and (start.status != "archived"):           # the version with only the disclosure is a step, never a text a film is made from
                start.status = "archived"
                db.commit()
        film_integrity.assert_clean(db, case, done, base.language)
        meta = speakers_of(done)
        paras = {s["id"]: _paragraphs(s["text"]) for s in stored_sections(done)}
        print("new spoken version", done.id, "from", args.base)
        print("share report", json.dumps(meta.get("share"), ensure_ascii=False))
        print("roles", json.dumps({r: {k: v for k, v in x.items() if k in ("filler_class", "age", "gender", "voice_name")} for r, x in meta["roles"].items()}, ensure_ascii=False))
        print("open findings", meta.get("open_findings"))
        for beat in args.samples.split(","):
            if beat in paras:
                mine = meta["paragraphs"].get(beat, {})
                for n, text in enumerate(paras[beat], 1):
                    print(f"[{beat} p{n} {mine.get(str(n), 'NARRATOR')}] {text}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--case", type=int, required=True)
    p.add_argument("--base", type=int, required=True)
    p.add_argument("--samples", default="B01,B02,B03")
    asyncio.run(main(p.parse_args()))
