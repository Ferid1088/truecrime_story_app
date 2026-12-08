"""Voice a few of the first-person turns of a spoken version with their cast voices (real ElevenLabs calls, booked to the case) and let the voice listener model judge them, before a film is made.

    PYTHONPATH=. .venv/bin/python scripts/film_perspective_voices.py --case 448 --language en --classes family,officer,pathologist
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
from pathlib import Path

from app.agents.runner import run_agent
from app.agents.story import stored_sections
from app.audiodrama.film_perspective import speakers_of
from app.core.ai_config import ai_config
from app.core.prompts import prompt
from app.db.base import SessionLocal
from app.db.models import Case, StoryVersion
from app.documentary.jobs import latest_spoken
from app.documentary.performance import blueprint_and_plan_for_version, build_directed_performance
from app.documentary.voice_render import VoiceRenderer
from app.providers.generation import get_generation_provider


async def main(args) -> None:
    with SessionLocal() as db:
        master = db.query(StoryVersion).filter(StoryVersion.case_id == args.case, StoryVersion.kind == "final", StoryVersion.language == "en").order_by(StoryVersion.id.desc()).first()
        spoken = latest_spoken(db, master, args.language)
        from app.audiodrama.film_perspective import FilmPerspective

        spoken = await FilmPerspective(db, args.case).apply(db, db.get(Case, args.case), master, spoken, args.language)         # the voices follow today's config (kept turns, new voices and styles)
        meta = speakers_of(spoken)
        if not meta:
            raise SystemExit("the newest spoken version has no first-person turns")
        sections = stored_sections(spoken)
        blueprint, plan = blueprint_and_plan_for_version(db, spoken)
        picks, seen = [], set()
        for wanted in args.classes.split(","):            # the first turn of a person of each wanted kind (family, officer, pathologist ...); of a relative the first two (`--family-turns`)
            count = 0
            for beat, paragraphs in meta["paragraphs"].items():
                role = next(iter(paragraphs.values()))
                if meta["roles"][role].get("filler_class") == wanted and count < (args.family_turns if wanted == "family" else 1):
                    seen.add(role)
                    picks.append((beat, int(next(iter(paragraphs))), role))
                    count += 1
        script = build_directed_performance(sections, args.language, blueprint, plan, perspective=meta) if blueprint and plan else None
        if script is None:
            raise SystemExit("no blueprint or audio plan for this version: the directed performance cannot be built")
        chosen = [next(b for b in script["blocks"] if b.get("speaker") == role and b["beats"][0]["beat_id"] == beat) for beat, _, role in picks]
        # one narrator block before the first turn, to compare the voices
        chosen.insert(0, next(b for b in script["blocks"] if b.get("speaker") is None))
        renderer = VoiceRenderer(db=db, budget_case_id=args.case, budget_stage=f"tts:{args.language}:perspective_check")
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        gen = get_generation_provider()
        manifest = await renderer.render({**script, "blocks": chosen, "block_count": len(chosen)}, case_id=args.case, story_version_id=spoken.id, output_dir=out)          # all turns in one pass, as the film does
        for number, (block, timed) in enumerate(zip(chosen, manifest["timeline"]["blocks"], strict=True), 1):
            wav = Path(timed["wav"])
            wav = wav if wav.is_absolute() else Path.cwd() / wav
            audio = wav.read_bytes()
            body = json.dumps({"language": args.language, "intended_words": block["text"], "intended_feeling": block.get("speaker") or "narrator", "intended_delivery": "neutral"}, ensure_ascii=False)
            got, _ = await run_agent("audiodrama_voice_listener", gen, body, system=prompt("audiodrama/voice_listener") + "\nAlso add \"cheerful\": true or false (does the voice sound cheerful, bright or friendly?) and \"pitch\": low, medium or high.", images=["data:audio/wav;base64," + base64.b64encode(audio).decode()])
            row = got if isinstance(got, dict) else {}
            print(f"{number} {block.get('speaker') or 'narrator'} ({block.get('voice_id') or ai_config.voice.for_language(args.language).voice_id}) {len(block['text'].split())} words: words {row.get('words')}, feeling {row.get('feeling')} ({row.get('feeling_matches')}), natural {row.get('natural')}, cheerful {row.get('cheerful')}, pitch {row.get('pitch')}, glitch {row.get('glitch')}: {row.get('note')}")
            print(f"   {block['text'][:160]}")
            print(f"   {wav}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--case", type=int, required=True)
    p.add_argument("--language", default="en")
    p.add_argument("--family-turns", type=int, default=2)
    p.add_argument("--classes", default="family,officer,pathologist,witness")
    p.add_argument("--out", default="data/audiodrama/film_voice_check")
    asyncio.run(main(p.parse_args()))
