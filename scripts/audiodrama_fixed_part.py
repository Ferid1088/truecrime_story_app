"""Make the candidate versions of the fixed part of a language (config `audiodrama.fixed_part`): the writer writes each version from its brief, the performance pass acts it, the voices speak it and it is mixed to an mp3
with the text beside it, for the owner to choose one. The approved text is then kept as `config/parameters/fixed_part_<language>.json` and reused in every video.

    PYTHONPATH=. .venv/bin/python scripts/audiodrama_fixed_part.py --language en --out-dir ~/Desktop [--versions 1 2 3] [--label "Fixed Part EN"]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from pathlib import Path

from app.agents.runner import run_agent
from app.audiodrama.agents import InteractionDirector
from app.audiodrama.dialogue import DialogueWriter
from app.audiodrama.parser import ScriptParser
from app.audiodrama.performer import PerformanceDirector
from app.audiodrama.production import DramaProduction
from app.audiodrama.store import save_plan
from app.core.ai_config import ai_config
from app.core.prompts import prompt
from app.db.base import SessionLocal
from app.providers.generation import get_generation_provider


def cast_table(cfg, language: str, roles) -> tuple[str, dict[str, object]]:
    """The cast table of one version: the narrator and each role with an unused voice of the language's pool that matches its gender and age."""
    narrator = cfg.narrator_names[0]
    rows, used, voices = [f"{narrator}  Bill {cfg.narrator_voice_id} narrator, a storyteller talking to a friend"], set(), {}
    for role in roles:
        pool = [v for v in cfg.pool(language) if v.gender == role.gender and v.id not in used]
        voice = next((v for v in pool if v.age == role.age), pool[0])
        used.add(voice.id)
        voices[role.role] = voice
        rows.append(f"{role.role}  {voice.name} {voice.id} {role.gender}, {role.age}, plain spoken, a person who was there")
    return "Cast\n" + "\n".join(rows), voices


def problems(text: str, cfg, language: str) -> list[str]:
    words = len(re.findall(r"\w+", " ".join(row for row in text.splitlines() if row.startswith("  "))))
    found = []
    if re.search(r"\d", text):
        found.append("digits in the words")
    if not 40 <= words <= 110:
        found.append(f"{words} spoken words, between 40 and 110")
    return found


def screenplay_of(number: int, table: str, body: str) -> str:
    return f"Fixed part {number}\n{table}\n\n=====================================================================\nScene 1 — Fixed part\n=====================================================================\n(space: none)\n{body}\n"


async def write(db, cfg, language: str, version, roles_text: str) -> str:
    gen = get_generation_provider()
    payload = {"language": language, "narrator": cfg.narrator_names[0], "brief": version.brief, "roles": [r.model_dump() for r in version.roles]}
    last = ""
    for _ in range(3):
        if last:
            payload = {**payload, "your_last_text_was_refused_fix_this": last}
        result = await run_agent("audiodrama_dialogue_writer", gen, json.dumps(payload, ensure_ascii=False), system=prompt("audiodrama/fixed_part"), prefix=DialogueWriter._prefix(language))
        text = result.text
        text = re.sub(r"^```\w*\n|\n```$", "", text.strip()).strip()
        text = re.sub(r"(»)[.:]\s*$", r"\1", text, flags=re.M)
        for wrong, right in cfg.dialogue.foreign_marks.get(language, {}).items():
            text = text.replace(wrong, right)         # a stray mark after a tone's closing mark
        found = problems(text, cfg, language)
        if not found:
            try:
                ScriptParser(cfg).parse(screenplay_of(0, roles_text, text), language)
            except Exception as error:
                found = [f"the text could not be read: {error}"]
        if not found:
            return text
        last = "; ".join(found)
    raise SystemExit(f"version {version.id}: the text failed its checks: {last}")


async def main(args) -> None:
    cfg = ai_config.audiodrama_settings()
    out = Path(args.out_dir).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    for version in (v for v in cfg.fixed_part.versions if v.id in args.versions):
        work = Path(cfg.work_dir) / f"fixed_part_{args.language}_v{version.id}"
        work.mkdir(parents=True, exist_ok=True)
        with SessionLocal() as db:
            table, _voices = cast_table(cfg, args.language, version.roles)
            body = await write(db, cfg, args.language, version, table)
            screenplay = screenplay_of(version.id, table, body)
            (work / "source.txt").write_text(screenplay, encoding="utf-8")
            parser = ScriptParser(cfg)
            script = parser.parse(screenplay, args.language)
            profiles = {r.role: {} for r in version.roles}
            performed, _record = await PerformanceDirector(db, None).perform(script, screenplay, profiles)
            (work / "performed.txt").write_text(performed, encoding="utf-8")
            script = parser.parse(performed, args.language)
            plan = await InteractionDirector(db, None).direct(script, sounds=False)
            plan.profiles = {**profiles, **plan.profiles}
            save_plan(plan, work / "plan.json")
        production = DramaProduction(Path(cfg.work_dir))
        dry = await production.prepare(script, work / "review")
        label = f"{args.label} - Version {version.id}"
        result = await production.render(script, out / f"{label}.mp3", work / "review", approved=True, plan_file=work / "plan.json")
        (out / f"{label}.txt").write_text(f"{version.name}\n\n{performed}", encoding="utf-8")
        print(f"version {version.id} ({version.name}): {result.seconds:.1f} s, {dry.paid_characters} characters voiced, findings {[f.kind for f in result.findings]}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--language", default="en")
    p.add_argument("--out-dir", required=True)
    p.add_argument("--versions", type=int, nargs="+", default=[1, 2, 3])
    p.add_argument("--label", default="Fixed Part EN")
    asyncio.run(main(p.parse_args()))
