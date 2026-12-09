"""Casts one person of a saved spoken version again with the gender the source gives (`FilmPerspective.recast`), keeps the performed text of the version (the cache of the performance pass is moved to the new key: nothing
is performed again) and voices only that person's turns with the new voice into the version's `people` folder (every other take is found by its content and not paid again). Prints the credits the provider charged."""

from __future__ import annotations

import argparse
import asyncio
import shutil
from pathlib import Path

from app.agents.story import stored_sections
from app.audiodrama.film_perspective import FilmPerspective, speakers_of
from app.audiodrama.film_voices import FilmVoices
from app.db.base import SessionLocal
from app.db.models import Case, StoryVersion
from app.documentary.performance import blueprint_and_plan_for_version, build_directed_performance


def turn_blocks(db, version: StoryVersion) -> list[dict]:
    blueprint, plan = blueprint_and_plan_for_version(db, version)
    script = build_directed_performance(stored_sections(version), version.language or "en", blueprint, plan, perspective=speakers_of(version))
    return [b for b in script["blocks"] if b.get("speaker")]


async def main(args) -> None:
    with SessionLocal() as db:
        version = db.get(StoryVersion, args.version)
        case = db.get(Case, version.case_id)
        folder = Path(args.out)
        before = turn_blocks(db, version)
        old = FilmVoices(db, case.id, version.language, {b["speaker"]: b["person"] for b in before}, folder)._cache(before)
        FilmPerspective(db, case.id).recast(db, version, args.role, args.gender, version.language or "en")
        blocks = turn_blocks(db, version)
        people = FilmVoices(db, case.id, version.language, {b["speaker"]: b["person"] for b in blocks}, folder)
        new = people._cache(blocks)
        if not new.exists():          # the performed text of the version stays: the file of the old key, else the newest performed file that holds every turn of the film
            source = old if old.exists() else next((f for f in sorted(folder.glob("performed_*.txt"), key=lambda f: -f.stat().st_mtime) if all(b["block_id"] in f.read_text(encoding="utf-8") for b in blocks)), None)
            if source is None:
                raise SystemExit("no performed text of this version is kept: the performance pass would be made again")
            shutil.copy(source, new)
        await people.prepare(blocks)
        person = speakers_of(version)["roles"][args.role]
        print("recast", args.role, "->", person["gender"], person["voice_name"], person.get("honorific"))
        credits = 0
        for block in (b for b in blocks if b["speaker"] == args.role):
            take, report = await people.take(block)
            credits += report[0]["credits_paid"]
            print(block["block_id"], round(take.duration, 1), "s", "credits", report[0]["credits_paid"])
        print("credits charged", credits, "characters of the judge's turns", sum(len(b["text"]) for b in blocks if b["speaker"] == args.role))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--version", type=int, required=True)
    p.add_argument("--role", required=True)
    p.add_argument("--gender", required=True)
    p.add_argument("--out", required=True)
    asyncio.run(main(p.parse_args()))
