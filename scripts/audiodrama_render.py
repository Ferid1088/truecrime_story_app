"""Make an audio drama in two steps, with the owner's review between them.
    1. PYTHONPATH=. .venv/bin/python scripts/audiodrama_render.py OUT.mp3 --screenplay SCREENPLAY.txt [--language fa] [--narrator-voice ID]
       (or --case 448 [--minutes N]: the writer first makes the screenplay of the whole case, act by act as the case's story plan has it, from the English final; N defaults to the length of the English final; kept beside the mp3)
       (--native-review with --screenplay: the native editor first rewrites what a native speaker would not say; the reviewed text is kept as OUT.screenplay.txt)
       With --screenplay-only it stops after the screenplay. Otherwise it voices every line alone and writes the dry takes to OUT.review/ (one numbered mp3 per line and index.txt). Nothing is mixed.
    2. The same command with --drama-version ID (the drama the owner approved in the app: Farsi review > Audio drama voices), or with --approve-mix, only after the owner has listened to the dry takes: directs, makes the sounds, mixes OUT.mp3.
       The director's plan (--plan, else OUT.plan.json) is kept and reused: edit it by hand if you like. A take that changed since the review stops the mix."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from app.audiodrama.agents import DramaWriter
from app.audiodrama.parser import ScriptParser
from app.audiodrama.production import DramaProduction
from app.audiodrama.source import case_source
from app.audiodrama.versions import save_drama
from app.core.ai_config import ai_config
from app.db.base import SessionLocal
from app.db.models import Case, StoryVersion
from app.documentary.block_review.drama_review import approved_takes, script_of


async def mix_reviewed(args, out: Path) -> int:
    """The mix of a drama version the owner approved in the app (Farsi review > Audio drama voices): no flag of the command line stands for his approval."""
    with SessionLocal() as db:
        version = db.get(StoryVersion, args.drama_version)
        script, reviewed = script_of(version), approved_takes(db, version)
    result = await DramaProduction(narrator_voice_id=args.narrator_voice).render(script, out, None, approved=True, plan_file=Path(args.plan) if args.plan else out.with_suffix(".plan.json"),
                                                                              reviewed=reviewed)
    print(f"{result.path}: {result.seconds:.1f} s, fixed {len(result.fixed)}, open findings {len(result.findings)}")
    return 0


async def main(args) -> int:
    out = Path(args.out)
    if args.drama_version:
        return await mix_reviewed(args, out)
    if args.case:
        with SessionLocal() as db:
            source = case_source(db, args.case)
            minutes = args.minutes or round(sum(a.words for a in source.acts) / ai_config.words_per_minute_for("en"))
            app_voice = ai_config.voice.languages[args.language].voice_id
            narrator = {"name": "narrator", "id": args.narrator_voice or app_voice}
            voices = [{"name": name, "id": voice_id} for name, voice_id in (
                ("George", "JBFqnCBsd6RMkjVDRZzb"), ("Rachel", "21m00Tcm4TlvDq8ikWAM"), ("Charlie", "IKne3meq5aSn9XLyUdCD"),
                ("Charlotte", "XB0fDUnXU5powFXDhCwa"), ("Clyde", "2EiwWnXFnvU5JabPnv8n"))]
            text, script = await DramaWriter(db, args.case).write_acts(source, args.language, narrator, voices, minutes)
            row = save_drama(db, db.get(Case, args.case), source, text, script, args.language, {"minutes": minutes, "from_final_id": source.final_id, "adaptation": True})
            print(f"saved as version {row.id} (kind drama, language {args.language}, from the English final {source.final_id} and plan {source.plan_id})")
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
    if args.screenplay_only:
        print(f"screenplay: {out.with_suffix('.screenplay.txt')} ({len(script.lines())} lines in {len(script.scenes)} scenes). Nothing is voiced.")
        return 0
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
    parser.add_argument("--minutes", type=float, help="with --case: the length of the whole drama (default: the length of the English final)")
    parser.add_argument("--native-review", action="store_true", help="with --screenplay: the native editor rewrites what a native speaker would not say, before the dry takes")
    parser.add_argument("--screenplay-only", action="store_true", help="write (and, with --case, save) the screenplay and stop: no voice is made")
    parser.add_argument("--narrator-voice")
    parser.add_argument("--plan")
    parser.add_argument("--drama-version", type=int, help="mix the drama version the owner approved in the app (no --approve-mix: the app's review is the approval)")
    parser.add_argument("--approve-mix", action="store_true", help="the owner has listened to the dry takes and approves them")
    arguments = parser.parse_args()
    if not arguments.drama_version and bool(arguments.case) == bool(arguments.screenplay):
        parser.error("give a screenplay file or --case")
    sys.exit(asyncio.run(main(arguments)))
