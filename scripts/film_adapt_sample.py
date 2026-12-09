"""A live sample of the native adaptation: beats of the English spoken version adapted into a language (chunk by chunk, with the checks and repair rounds), the adapted turns printed, and with `--voice` the turns voiced
by the audio-drama stack with the language's own casting. Nothing is saved as a version."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from app.agents.story import _paragraphs, stored_sections
from app.audiodrama.film_adapt import FilmAdaptation
from app.audiodrama.film_perspective import Turn
from app.audiodrama.film_voices import FilmVoices
from app.db.base import SessionLocal
from app.db.models import Case, StoryVersion
from app.documentary.jobs import latest_spoken


async def main(args) -> None:
    with SessionLocal() as db:
        case = db.get(Case, args.case)
        master = db.query(StoryVersion).filter(StoryVersion.case_id == args.case, StoryVersion.kind == "final", StoryVersion.language == "en").order_by(StoryVersion.id.desc()).first()
        source = latest_spoken(db, master, "en")
        struct = json.loads(source.narrative_structure)
        meta = struct["perspective"]
        paras = {s["id"]: _paragraphs(s["text"]) for s in stored_sections(source)}
        wanted = args.beats.split(",")
        adapter = FilmAdaptation(db, args.case)
        adapter.culprits, adapter.beat_acts = adapter._poirot(db, case, struct)
        adapted, left = await adapter._chunk(wanted, paras, meta, args.language)
        blocks, roles = [], {}
        for beat in wanted:
            for number, role in (meta["paragraphs"].get(beat) or {}).items():
                text = adapted[beat][int(number) - 1]
                title = adapter.titles[role]["title"]
                print(f"[{args.language}] {beat} {title}: {text}")
                blocks.append({"block_id": f"{beat}_{number}", "speaker": title, "text": text})
                roles[title] = {**{k: v for k, v in meta["roles"][role].items() if not k.startswith("voice_")}, "who": adapter.titles[role]["who"]}
        from app.documentary import speaker_labels as SL

        people = {adapter.titles[r]["title"]: {**x, "who": adapter.titles[r]["who"]} for r, x in meta["roles"].items() if r in adapter.titles}
        labeller = SL.Labeller(args.language, SL.entries_of(db, case), people, adapter.written_names)
        for act in (1, 2):
            print(f"labels at act {act}:", labeller.titles(sorted(people), act))
        turns = [Turn(b["block_id"].split("_")[0], int(b["block_id"].split("_")[1]), b["speaker"], "", "") for b in blocks]
        voices = adapter._voices(roles, turns, args.language)
        print("voices:", {r: v["voice_name"] + "/" + v["voice_tone"] for r, v in voices.items()})
        if args.voice:
            for block in blocks:
                block["person"] = {**roles[block["speaker"]], **voices[block["speaker"]]}
            people = FilmVoices(db, args.case, args.language, {b["speaker"]: b["person"] for b in blocks}, Path(args.out))
            await people.prepare(blocks)
            for block in blocks:
                take, report = await people.take(block)
                print(block["block_id"], round(take.duration, 1), "s", take.path, report)
            print("paid characters", people.studio.paid_characters)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--case", type=int, required=True)
    p.add_argument("--language", required=True)
    p.add_argument("--beats", default="B03,B04,B05,B06")
    p.add_argument("--voice", action="store_true")
    p.add_argument("--out", default="data/audiodrama/film_adapt_sample")
    asyncio.run(main(p.parse_args()))
