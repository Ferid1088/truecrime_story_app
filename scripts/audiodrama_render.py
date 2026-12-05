"""Make an audio drama in two steps, with the owner's review between them.
    1. PYTHONPATH=. .venv/bin/python scripts/audiodrama_render.py OUT.mp3 --screenplay SCREENPLAY.txt [--language fa] [--narrator-voice ID]
       (or --case 448 [--minutes 5]: the writer first makes the screenplay from the case's spoken text, kept beside the mp3)
       (--native-review with --screenplay: the native editor first rewrites what a native speaker would not say; the reviewed text is kept as OUT.screenplay.txt)
       Voices every line alone and writes the dry takes to OUT.review/ (one numbered mp3 per line and index.txt). Nothing is mixed.
    2. The same command with --approve-mix, only after the owner has listened to the dry takes: directs, makes the sounds, mixes OUT.mp3.
       The director's plan (--plan, else OUT.plan.json) is kept and reused: edit it by hand if you like. A take that changed since the review stops the mix."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from app.audiodrama.agents import DramaWriter, case_story
from app.audiodrama.parser import ScriptParser
from app.audiodrama.production import DramaProduction
from app.core.ai_config import ai_config
from app.db.base import SessionLocal


async def main(args) -> int:
    out = Path(args.out)
    if args.case:
        with SessionLocal() as db:
            story = case_story(db, args.case, args.language)
            app_voice = ai_config.voice.languages[args.language].voice_id
            narrator = {"name": "narrator", "id": args.narrator_voice or app_voice}
            voices = [{"name": name, "id": voice_id} for name, voice_id in (
                ("George", "JBFqnCBsd6RMkjVDRZzb"), ("Rachel", "21m00Tcm4TlvDq8ikWAM"), ("Charlie", "IKne3meq5aSn9XLyUdCD"),
                ("Charlotte", "XB0fDUnXU5powFXDhCwa"), ("Clyde", "2EiwWnXFnvU5JabPnv8n"))]
            text, script = await DramaWriter(db, args.case).write(story, args.language, narrator, voices, args.minutes)
        out.with_suffix(".screenplay.txt").write_text(text, encoding="utf-8")
    else:
        text = Path(args.screenplay).read_text(encoding="utf-8")
        script = ScriptParser().parse(text, args.language)
        if args.native_review:
            text, record = await DramaWriter().native_review(script, args.language, text)
            out.with_suffix(".screenplay.txt").write_text(text, encoding="utf-8")
            out.with_suffix(".native.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"native editor: {len(record.get('changed', []))} lines rewritten, {len(record.get('kept_original', {}))} kept. Reviewed screenplay: {out.with_suffix('.screenplay.txt')}"
                  " (give it as --screenplay for the next steps, so the takes and the mix use these words).")
    review = out.with_suffix(".review")
    production = DramaProduction(narrator_voice_id=args.narrator_voice)
    if not args.approve_mix:
        dry = await production.prepare(script, review)
        print(f"{len(dry.files)} dry takes in {dry.directory} (index: {dry.index.name}), {dry.paid_characters} characters voiced. Nothing is mixed: the owner listens first.")
        for finding in dry.findings:
            print(f"  {finding.kind} {finding.line_id}: {finding.message}")
        return 0
    plan_file = Path(args.plan) if args.plan else out.with_suffix(".plan.json")
    result = await production.render(script, out, review, approved=True, plan_file=plan_file)
    print(f"{result.path}: {result.seconds:.1f} s, fixed {len(result.fixed)}, open findings {len(result.findings)}")
    for finding in result.findings:
        print(f"  {finding.kind} {finding.line_id}: {finding.message}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out")
    parser.add_argument("--screenplay")
    parser.add_argument("--case", type=int)
    parser.add_argument("--language", default="fa")
    parser.add_argument("--minutes", type=float, default=5.0)
    parser.add_argument("--native-review", action="store_true", help="with --screenplay: the native editor rewrites what a native speaker would not say, before the dry takes")
    parser.add_argument("--narrator-voice")
    parser.add_argument("--plan")
    parser.add_argument("--approve-mix", action="store_true", help="the owner has listened to the dry takes and approves them")
    arguments = parser.parse_args()
    if bool(arguments.case) == bool(arguments.screenplay):
        parser.error("give a screenplay file or --case")
    sys.exit(asyncio.run(main(arguments)))
