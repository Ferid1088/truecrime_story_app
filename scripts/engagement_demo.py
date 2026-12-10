"""Makes the owner's samples of the call-to-action: the spoken versions, the animation preview and a placement example.

    .venv/bin/python scripts/engagement_demo.py audio  --language en --out DIR      (paid: ElevenLabs, only for a wording not yet on disk)
    .venv/bin/python scripts/engagement_demo.py preview --language en --out FILE.mp4
    .venv/bin/python scripts/engagement_demo.py snippet --case 448 --version 1503 --out FILE.mp4      (read only: no film job)
    .venv/bin/python scripts/engagement_demo.py placement --language en --blueprint FILE.json [--audio-plan FILE.json] --out FILE.txt
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.ai_config import ai_config  # noqa: E402
from app.engagement.block import CtaBlockMaker  # noqa: E402
from app.engagement.planner import EngagementPlanner, beats_from_blueprint  # noqa: E402
from app.engagement.preview import render_preview  # noqa: E402
from app.engagement.voice import CtaVoice  # noqa: E402


def audio(language: str, out: Path) -> None:
    cta = CtaVoice().render(language)
    target = out / f"CTA {language.upper()} - Audio.mp3"
    shutil.copyfile(cta.mp3, target)
    print(f"{target.name}: {cta.seconds:.1f} s, {'paid ' + str(cta.characters) + ' characters' if cta.paid else 'from cache'}")


def placement(language: str, blueprint: Path, out: Path, audio_plan: Path | None) -> None:
    cfg = ai_config.engagement_settings()
    raw = json.loads(blueprint.read_text(encoding="utf-8"))
    cues, pauses = {}, {}
    if audio_plan is not None:
        for b in json.loads(audio_plan.read_text(encoding="utf-8"))["plan"]["beats"]:
            after = b.get("after") or {}
            cues[b["beat_id"]], pauses[b["beat_id"]] = after.get("type"), float(after.get("seconds") or 0.0)
    beats = beats_from_blueprint(raw, ai_config.words_per_minute_for(language), cues, pauses)
    planner = EngagementPlanner(cfg)
    block = asyncio.run(CtaBlockMaker().make(language))
    plan = planner.plan(beats, language, block.seconds)
    problems = planner.check(plan, beats)
    by_id = {b.beat_id: b for b in beats}
    w = cfg.window
    clock = lambda t: f"{int(t // 60):d}:{int(t % 60):02d}"      # noqa: E731
    lines = [f"Placement example (planner output, nothing rendered). Film length by words: {plan.film_seconds / 60:.1f} min. "
             f"One CTA per film, the whole block inside minute {w.from_minutes:g} to {w.to_minutes:g}.", ""]
    if plan.moment:
        m = plan.moment
        lines += [f"[{clock(m.start)}] CTA block ({m.seconds:.1f} s: page turn, voice, page turn, {cfg.block.silence_after_voice_seconds:g} s silence) after beat {m.after_beat}: {by_id[m.after_beat].summary}",
                  f"      why: {'; '.join(m.why)} (score {m.score})"]
    lines += [f"Warning: {x}" for x in plan.warnings]
    lines += ["", f"Check of the placed moment against the rules: {problems or 'passed'}", "", "Lines inside the window the planner refused:"]
    lines += [f"  [{clock(r['time'])}] after {r['after_beat']}: {r['reason']}" for r in plan.refused] or ["  none"]
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


def snippet(out: Path, case: int, version: int, language: str, before: float, after: float) -> None:
    """A test snippet of a real narration with the block in it: the narration's own audio before and after the planned line, the block between (built by the
    voice stage's own code on the real timeline, read only), the card over a neutral picture and the subtitles of the real sentences. No film job is started."""
    import copy
    import subprocess
    import tempfile

    import numpy as np

    from app.db.base import SessionLocal
    from app.documentary import audio as A
    from app.documentary.production.script import sentence_subtitles
    from app.engagement.overlay import EngagementOverlay
    from app.engagement.preview import neutral_ground
    from app.engagement.stage import EngagementStage, engagement_windows

    folder = Path(__file__).resolve().parents[1] / "data" / "cases" / str(case) / "audio" / language / f"v{version}"
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    tl = manifest["timeline"]
    blocks, words, sentences = copy.deepcopy(tl["blocks"]), copy.deepcopy(tl["words"]), copy.deepcopy(tl["sentences"])
    spans = {b["beat_id"]: dict(b) for b in tl["beats"]}
    pieces, after_block = [], []
    for b in blocks:
        pieces.append(b["wav"])
        after_block.append(len(pieces))
    info = asyncio.run(EngagementStage(SessionLocal()).insert(language=language, story_version_id=version, pieces=pieces, after_block=after_block, timeline_blocks=blocks,
                                                               words=words, sentences=sentences, beat_spans=spans, sample_rate=ai_config.loudness.sample_rate))
    if not info["placed"]:
        raise SystemExit(f"no call-to-action in this film: {info['why']}")
    start, block_seconds = info["start"], info["block_seconds"]
    source = folder / ("narration_enhanced.wav" if (folder / "narration_enhanced.wav").exists() else "narration.wav")
    rate = ai_config.loudness.sample_rate
    t_from, t_to = max(0.0, start - before), start + block_seconds + after
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        head, tail, joined = tmp / "head.wav", tmp / "tail.wav", tmp / "audio.wav"
        A.to_wav(source, head, rate, start=t_from, end=start)
        A.to_wav(source, tail, rate, start=start, end=start + after)
        A.concat_wavs([head, info["wav"], tail], joined)
        total = A.probe_duration(joined)
        subs = [s for s in sentence_subtitles(sentences, words) if t_from <= s["start"] < t_to]
        script = {"language": language, "duration": total, "subtitles": [{**s, "start": s["start"] - t_from, "end": s["end"] - t_from} for s in subs],
                  "engagement": engagement_windows({"engagement": {**info, "start": start - t_from, "end": info["end"] - t_from}})}
        from app.documentary.render.engine import Overlays

        W, H, fps = ai_config.render.width, ai_config.render.height, ai_config.render.fps
        overlay, subtitles = EngagementOverlay(script, W, H), Overlays(script, W, H, True)
        ground = neutral_ground(W, H, ai_config.engagement_settings().preview.ground_top, ai_config.engagement_settings().preview.ground_bottom)
        cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-", "-i", str(joined), "-c:v", "libx264",
               "-preset", ai_config.render.preset, "-crf", str(ai_config.render.crf), "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-t", f"{total:.3f}", str(out)]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        for f in range(round(total * fps)):
            t = f / fps
            proc.stdin.write(np.ascontiguousarray(subtitles.apply(overlay.apply(ground, t), t)).tobytes())
        proc.stdin.close()
        err = proc.stderr.read().decode(errors="replace")
        if proc.wait() != 0:
            raise SystemExit(f"ffmpeg failed: {err[-300:]}")
        print(json.dumps({"out": str(out), "snippet_from_film_s": round(t_from, 2), "block_start_in_film_s": start, "block_end_in_film_s": round(start + block_seconds, 2),
                          "card_on_s": [round(start - t_from, 2), round(info["end"] - t_from, 2)], "subtitles_in_snippet": [s["text"] for s in subs if s["start"] >= start - 1]}, indent=1))


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("what", choices=["audio", "preview", "placement", "snippet"])
    p.add_argument("--language", default="en")
    p.add_argument("--out", required=True)
    p.add_argument("--blueprint")
    p.add_argument("--audio-plan")
    p.add_argument("--case", type=int, default=448)
    p.add_argument("--version", type=int, default=1503)
    a = p.parse_args()
    out = Path(a.out)
    if a.what == "audio":
        audio(a.language, out)
    elif a.what == "preview":
        print(render_preview(a.language, out))
    elif a.what == "snippet":
        snippet(out, a.case, a.version, a.language, 10.0, 5.0)
    else:
        placement(a.language, Path(a.blueprint), out, Path(a.audio_plan) if a.audio_plan else None)


if __name__ == "__main__":
    main()
