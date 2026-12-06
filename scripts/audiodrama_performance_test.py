"""The first minutes of a case's drama, performed and staged anew (an exploration, not the full drama): cut the first scenes of a drama version, cast them from the language's pool, let the
director read the characters' traits, run the performance pass, save the result as a new drama version and voice the dry takes for the owner's review. The mix is a separate step (--mix)
and only for this piece: it is made on the owner's explicit request and marked as a test.

    PYTHONPATH=. .venv/bin/python scripts/audiodrama_performance_test.py --case 448 --from-version 1563 --scenes 4 --work data/audiodrama/test1           (text, plan, version)
    ... --voice                                                                                                                                       (the dry takes)
    ... --mix "OUT.mp3"                                                                                                                               (the 5-minute mix, a test)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path

from app.audiodrama.agents import InteractionDirector
from app.audiodrama.balance import assign_voices, recast_text
from app.audiodrama.models import DramaPlan
from app.audiodrama.parser import ScriptParser
from app.audiodrama.performer import PerformanceDirector
from app.audiodrama.production import DramaProduction
from app.audiodrama.source import case_source
from app.audiodrama.store import save_plan
from app.audiodrama.versions import save_drama
from app.core.ai_config import ai_config
from app.db.base import SessionLocal
from app.db.models import Case, StoryVersion


def first_scenes(text: str, count: int) -> str:
    """The cast and the first `count` scenes of a screenplay text."""
    rows = text.splitlines()
    heads = [i for i, row in enumerate(rows) if re.match(r"^scene\s*\d+", row.strip(), re.IGNORECASE) and not row.startswith(" ")]
    stop = heads[count] - 1 if len(heads) > count else len(rows)
    return "\n".join(rows[:stop]).rstrip() + "\n"


def gender_of_roles(script) -> dict[str, str]:
    """The gender of each old voice id, read from the role's description (the old cast voices are not in the language's pool)."""
    return {c.voice_id: ("female" if re.search(r"(?<!\S)(زنی|زن|خانم|دختر)", c.description) else "male") for c in script.characters.values() if not c.is_narrator}


async def build(args, work: Path) -> None:
    cfg = ai_config.audiodrama_settings()
    with SessionLocal() as db:
        text = first_scenes(db.get(StoryVersion, args.from_version).story_text, args.scenes)
        parser = ScriptParser(cfg)
        script = parser.parse(text, "fa")
        text = recast_text(text, script, assign_voices(script, cfg, gender_of_roles(script)), cfg)
        (work / "source.txt").write_text(text, encoding="utf-8")
        script = parser.parse(text, "fa")
        DramaProduction().cast(script, DramaPlan())
        director = InteractionDirector(db, args.case)
        first_plan = await director.direct(script)
        print("traits read for", list(first_plan.profiles))
        performed, record = await PerformanceDirector(db, args.case).perform(script, text, first_plan.profiles)
        (work / "performed.txt").write_text(performed, encoding="utf-8")
        (work / "performance_record.json").write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
        script = parser.parse(performed, "fa")
        plan = await InteractionDirector(db, args.case).direct(script)
        plan.profiles = {**first_plan.profiles, **plan.profiles}
        save_plan(plan, work / "plan.json")
        source = case_source(db, args.case)
        row = save_drama(db, db.get(Case, args.case), source, performed, parser.parse(performed, "fa"), "fa",
                         {"scratch": True, "test": "performance test 1", "scenes": args.scenes, "from_version": args.from_version})
        (work / "version.txt").write_text(str(row.id), encoding="utf-8")
        print(f"saved as version {row.id}; text {work / 'performed.txt'}")


async def voice(args, work: Path) -> None:
    version_id = int((work / "version.txt").read_text())
    with SessionLocal() as db:
        version = db.get(StoryVersion, version_id)
        script = ScriptParser().parse(version.story_text, "fa")
    production = DramaProduction(Path(ai_config.audiodrama_settings().work_dir))
    dry = await production.prepare(script, work / "review")
    print(f"{len(dry.files)} dry takes in {dry.directory}; {dry.paid_characters} characters voiced")
    for finding in dry.findings:
        print(f"  {finding.kind} {finding.line_id}: {finding.message}")


async def mix(args, work: Path) -> None:
    version_id = int((work / "version.txt").read_text())
    with SessionLocal() as db:
        script = ScriptParser().parse(db.get(StoryVersion, version_id).story_text, "fa")
    out = Path(args.mix)
    result = await DramaProduction(Path(ai_config.audiodrama_settings().work_dir)).render(script, out, work / "review", approved=True, plan_file=work / "plan.json")
    print(f"{result.path}: {result.seconds:.1f} s, fixed {len(result.fixed)}, open findings {len(result.findings)}")
    for finding in result.findings:
        print(f"  {finding.kind} {finding.line_id}: {finding.message}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=int, required=True)
    parser.add_argument("--from-version", type=int, required=True)
    parser.add_argument("--scenes", type=int, default=4)
    parser.add_argument("--work", required=True)
    parser.add_argument("--voice", action="store_true")
    parser.add_argument("--mix")
    arguments = parser.parse_args()
    folder = Path(arguments.work)
    folder.mkdir(parents=True, exist_ok=True)
    step = voice if arguments.voice else mix if arguments.mix else build
    sys.exit(asyncio.run(step(arguments, folder)) or 0)
