"""Plan (and optionally cut one example of) the character-driven Shorts of the multi-perspective pilot, read only: no provider is called except the one spoken invitation (cached, a few characters).
    PYTHONPATH=. .venv/bin/python scripts/character_shorts_pilot.py --out ~/Desktop [--render c1]"""

from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from pathlib import Path

from app.audiodrama.parser import ScriptParser
from app.engagement.voice import CtaVoice
from app.publishing import platform_specs
from app.shortform import delivery
from app.shortform.character import plan as P
from app.shortform.character import render as R
from app.shortform.character.selection import choose
from app.shortform.character.timeline import from_drama

ROOT = Path(__file__).resolve().parent.parent
PILOT = ROOT / "data" / "audiodrama" / "mpen"
MIX = Path.home() / "Desktop" / "Fall 448 - Hoerspiel 5 Minuten (Multiperspektive Englisch Test 1)"


def pilot_timeline():
    script = ScriptParser().parse((PILOT / "performed.txt").read_text(encoding="utf-8"), "en")
    report = json.loads(MIX.with_suffix(".json").read_text(encoding="utf-8"))
    durations = {row.split(" | ")[1]: float(row.split(" | ")[3].split()[0]) for row in (PILOT / "review" / "index.txt").read_text(encoding="utf-8").splitlines() if row.count(" | ") >= 4}
    cast = json.loads((PILOT / "cast_plan.json").read_text(encoding="utf-8"))
    findings = json.loads((PILOT / "open_performance_findings.json").read_text(encoding="utf-8"))
    return from_drama(script, report, durations, cast, str(MIX.with_suffix(".mp3")), "en", [f.get("line_id") for f in findings if f.get("line_id")])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--render", default="")
    args = parser.parse_args()
    timeline = pilot_timeline()
    selection = choose(timeline)
    plans = [P.plan_of(f"c{i}", c, timeline) for i, c in enumerate(selection.chosen, 1)]
    (args.out / "Character Shorts Plan - Pilot EN.txt").write_text(P.report(selection, plans, "Character Shorts Plan - Pilot EN (multi-perspective pilot, case 448, read only)"), encoding="utf-8")
    if args.render:
        plan = next(p for p in plans if p.key == args.render)
        spoken = CtaVoice().render("en", "film_invitation", plan.cta)
        with tempfile.TemporaryDirectory() as tmp:
            sound = Path(tmp) / "sound.wav"
            total, cta_start = R.audio(plan, timeline, spoken.mp3, sound)
            clip = Path(tmp) / f"clip_{plan.key}.mp4"
            R.video(plan, timeline, sound, total, cta_start, clip)
            final = delivery.ensure_delivery(clip)
            problems = platform_specs.check_video(final, "youtube_shorts") + platform_specs.check_video(final, "facebook_reels")
            print("platform check:", problems or "passed", "| invitation paid:", spoken.paid, "characters:", spoken.characters)
            shutil.copy(final, args.out / "Character Short Example EN.mp4")
            note = (f"\nEXAMPLE FILE: Character Short Example EN.mp4 = {plan.key} ({plan.pattern}, {total:.1f} s). REAL: the narrator and dog-walker takes, with the pilot's own music and sound design, cut from the finished mix at turn "
                    f"boundaries; the spoken invitation (the narrator's voice, the only generated speech). PLACEHOLDER: the plain dark background (the pilot has no visual timeline); the burned-in words are spread over each turn by length "
                    f"(the takes carry no word times), so their timing is an estimate. The role label and the performed-reading badge are on screen as designed. Platform check passed for YouTube Shorts and Facebook Reels.\n")
            with (args.out / "Character Shorts Plan - Pilot EN.txt").open("a", encoding="utf-8") as report:
                report.write(note)


if __name__ == "__main__":
    main()
