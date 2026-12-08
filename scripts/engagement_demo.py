"""Makes the owner's samples of the call-to-action: the spoken versions, the animation preview and a placement example.

    .venv/bin/python scripts/engagement_demo.py audio  --language en --out DIR      (paid: ElevenLabs, only for a wording not yet on disk)
    .venv/bin/python scripts/engagement_demo.py preview --language en --kind spoken --out FILE.mp4
    .venv/bin/python scripts/engagement_demo.py placement --language en --blueprint FILE.json [--audio-plan FILE.json] [--simulate-minutes N] --out FILE.txt
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.ai_config import ai_config  # noqa: E402
from app.engagement.planner import EngagementPlanner, beats_from_blueprint  # noqa: E402
from app.engagement.preview import render_preview  # noqa: E402
from app.engagement.voice import CtaVoice  # noqa: E402


def audio(language: str, out: Path) -> None:
    cfg = ai_config.engagement_settings()
    voice, characters = CtaVoice(), 0
    for number, wording in enumerate(cfg.wording_for(language).spoken, start=1):
        cta = voice.render(language, wording.id, wording.text)
        characters += cta.characters if cta.paid else 0
        target = out / f"CTA {language.upper()} - Audio Version {number}.mp3"
        shutil.copyfile(cta.mp3, target)
        print(f"{target.name}: wording {wording.id}, {cta.seconds:.1f} s, {'paid ' + str(cta.characters) + ' characters' if cta.paid else 'from cache'}")
    print("characters paid in this run:", characters)


def placement(language: str, blueprint: Path, out: Path, audio_plan: Path | None, simulate_minutes: float | None) -> None:
    cfg = ai_config.engagement_settings()
    raw = json.loads(blueprint.read_text(encoding="utf-8"))
    wpm = ai_config.words_per_minute_for(language)
    cues, pauses = {}, {}
    if audio_plan is not None:
        for b in json.loads(audio_plan.read_text(encoding="utf-8"))["plan"]["beats"]:
            after = b.get("after") or {}
            cues[b["beat_id"]], pauses[b["beat_id"]] = after.get("type"), float(after.get("seconds") or 0.0)
    note = "the story as it is"
    if simulate_minutes:
        words = sum(int(b.get("words") or 0) for b in raw["beats"])
        factor = simulate_minutes * wpm / words
        for b in raw["beats"]:
            b["words"] = round(int(b.get("words") or 0) * factor)
        note = f"SIMULATION: every beat's words scaled x{factor:.2f} so the same story is {simulate_minutes:.0f} min long (no such story exists)"
    beats = beats_from_blueprint(raw, wpm, cues, pauses)
    planner = EngagementPlanner(cfg)
    plan = planner.plan(beats, language)
    problems = planner.check(plan, beats)
    by_id = {b.beat_id: b for b in beats}
    lines = [f"Placement example (planner output, nothing rendered; {note}). Film length by words: {plan.film_seconds / 60:.1f} min, "
             f"slots of its length tier: {', '.join(cfg.tier_for(plan.film_seconds / 60).slots)}", ""]
    clock = lambda t: f"{int(t // 60):d}:{int(t % 60):02d}"      # noqa: E731
    for m in plan.moments:
        b = by_id.get(m.after_beat or "")
        lines.append(f"[{clock(m.time)}] {m.slot} ({m.kind}, {m.seconds:.0f} s) after beat {m.after_beat}: {b.summary if b else ''}")
        lines.append(f"      why: {'; '.join(m.why)} (score {m.score})")
    lines += ["", f"Check of the placed moments against the rules: {problems or 'passed'}"]
    lines += [f"Warning: {w}" for w in plan.warnings]
    lines += ["", "Lines the planner refused inside the windows:"]
    lines += [f"  [{clock(r['time'])}] {r['slot']} after {r['after_beat']}: {r['reason']}" for r in plan.refused] or ["  none"]
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("what", choices=["audio", "preview", "placement"])
    p.add_argument("--language", default="en")
    p.add_argument("--kind", default="spoken")
    p.add_argument("--out", required=True)
    p.add_argument("--blueprint")
    p.add_argument("--audio-plan")
    p.add_argument("--simulate-minutes", type=float)
    a = p.parse_args()
    out = Path(a.out)
    if a.what == "audio":
        audio(a.language, out)
    elif a.what == "preview":
        print(render_preview(a.language, a.kind, out))
    else:
        placement(a.language, Path(a.blueprint), out, Path(a.audio_plan) if a.audio_plan else None, a.simulate_minutes)


if __name__ == "__main__":
    main()
