"""The performance pass of ALL of a case's first-person turns (the spoken version's people), without any voice: shows whether the film's turns pass the feeling chain and the craft checks before a voice is paid."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from app.agents.story import stored_sections
from app.audiodrama.film_perspective import speakers_of
from app.audiodrama.film_voices import FilmVoices
from app.db.base import SessionLocal
from app.db.models import StoryVersion
from app.documentary.jobs import latest_spoken
from app.documentary.performance import blueprint_and_plan_for_version, build_directed_performance


async def main(args) -> None:
    with SessionLocal() as db:
        master = db.query(StoryVersion).filter(StoryVersion.case_id == args.case, StoryVersion.kind == "final", StoryVersion.language == "en").order_by(StoryVersion.id.desc()).first()
        spoken = latest_spoken(db, master, args.language)
        meta = speakers_of(spoken)
        blueprint, plan = blueprint_and_plan_for_version(db, spoken)
        script = build_directed_performance(stored_sections(spoken), args.language, blueprint, plan, perspective=meta)
        turns = [b for b in script["blocks"] if b.get("speaker")]
        people = FilmVoices(db, args.case, args.language, {b["speaker"]: b["person"] for b in turns}, Path(args.out))
        await people.prepare(turns)
        for block in turns:
            print(block["block_id"], block["speaker"], "|", people.lines[block["block_id"]].marked or people.lines[block["block_id"]].text)
        print(f"{len(turns)} turns performed and checked")
        if args.voice:          # the take studio and the listener checks per turn (a take already made is found by its content and not paid again)
            for block in turns:
                before = people.studio.paid_characters
                take, report = await people.take(block)
                print(block["block_id"], f"{take.duration:.1f}s", "paid characters", people.studio.paid_characters - before, report)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--case", type=int, required=True)
    p.add_argument("--language", default="en")
    p.add_argument("--out", default="data/audiodrama/film_perform_all")
    p.add_argument("--voice", action="store_true")
    asyncio.run(main(p.parse_args()))
