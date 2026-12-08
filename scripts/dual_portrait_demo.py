"""A short film of the pencil drawing made from real photos of a case: two portraits of one person side by side (the dual mode) or one (the
existing single portrait), through the same planner, drawing layer, logo and watermark the films use. Nothing here calls a provider.

    python scripts/dual_portrait_demo.py --case 444 --codes VIS_005894 VIS_005898 --out OUT_DIR --video dual.mp4   (two photos: a pair)
    python scripts/dual_portrait_demo.py --case 444 --codes VIS_005894 --out OUT_DIR --video single.mp4            (one photo: the single portrait)

The portraits are drawn here in `--drawing-seconds` instead of the config's `base_seconds` (so a test lasts seconds, not minutes), by the same
`ColourPortraitDrawing`; the planner runs over the film's shots with the real pool (rights gate, look, detail). A JSON report goes to stdout
and stills at chosen moments go to OUT_DIR."""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path

import cv2
import numpy as np

from app.core.ai_config import ai_config
from app.db.base import SessionLocal
from app.db.models import VisualAsset
from app.documentary import storage
from app.documentary.drawing import plan as DP
from app.documentary.drawing import portraits as DRP
from app.documentary.drawing.portrait import CH, CW
from app.documentary.drawing.portrait_colour import ColourPortraitDrawing
from app.documentary.mvp import describe as DS
from app.documentary.render.drawing_layer import DrawingLayer
from app.documentary.render.logo import LogoBug
from app.documentary.render.watermark import Watermark
from app.documentary.visuals import rights

PICTURE_SECONDS = 3.0          # a corner window over a picture first, then the gap in which the drawing fills the screen
PICTURE_GREY = 32              # the stand-in picture behind the window
TAIL_SECONDS = 3.0             # black after the drawings, to show that nothing restarts


def make_portrait(photo: Path, folder: Path, seconds: float) -> dict:
    start = time.monotonic()
    record = ColourPortraitDrawing(photo).render(folder, seconds=seconds)
    return {**record, "made_in": round(time.monotonic() - start, 1)}


def run(args: argparse.Namespace) -> dict:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    ai_config.drawing_settings().base_seconds = args.drawing_seconds
    with SessionLocal() as db:
        assets = [db.query(VisualAsset).filter_by(case_id=args.case, asset_code=c).one() for c in args.codes]
        pool = [DP.Portrait(a.asset_code, i + 1, 0.0, None, **DRP.pair_facts(a, set(DS.people_of(a)))) for i, a in enumerate(assets)]
        rights_of = {a.asset_code: {"rights_status": a.rights_status, "usable": rights.usable(a), "provider": a.provider} for a in assets}
        photos = {a.asset_code: storage.resolve(a.local_path) for a in assets}
    made = {code: make_portrait(photos[code], out / code, args.drawing_seconds) for code in photos}
    total = args.drawing_seconds                      # the drawings fill the film's picture and gap, so the planner runs them at normal speed
    shots = [{"kind": "image", "start": 0.0, "end": PICTURE_SECONDS},
             {"kind": "black", "start": PICTURE_SECONDS, "end": total, "bare": True}]
    plan = DP.plan_drawing(shots, pool)
    film_seconds = total + TAIL_SECONDS
    segments = [{**s, "fade_in": i == 0, "fade_out": False, "grow_in": True, "grow_out": False}
                for i, s in enumerate(plan.segments)]
    script = {"language": "en", "duration": film_seconds, "logo": {"windows": [[0.0, film_seconds]]},
              "drawing": {"rtl": False, "portraits": {c: {**m, "width": CW, "height": CH} for c, m in made.items()},
                          "segments": segments}}
    width, height, fps = ai_config.render.width, ai_config.render.height, ai_config.render.fps
    layer, logo, watermark = DrawingLayer(script, width, height), LogoBug(script, width, height), Watermark(script, width, height)
    stills = {round(float(t), 2) for t in args.stills}
    command = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
               "-c:v", "libx264", "-preset", ai_config.render.preset, "-crf", str(ai_config.render.crf), "-pix_fmt", "yuv420p",
               "-movflags", "+faststart", str(out / args.video)]
    proc = subprocess.Popen(command, stdin=subprocess.PIPE)
    start = time.monotonic()
    frames = int(film_seconds * fps)
    try:
        for f in range(frames):
            t = f / fps
            base = np.full((height, width, 3), PICTURE_GREY if t < PICTURE_SECONDS else 0, np.uint8)
            frame = watermark.apply(logo.apply(layer.apply(base, t), t), t)
            if round(t, 2) in stills:
                cv2.imwrite(str(out / f"still_{args.video.removesuffix('.mp4')}_{t:05.2f}.png"), cv2.cvtColor(frame, cv2.COLOR_RGB2BGR))
            proc.stdin.write(np.ascontiguousarray(frame).tobytes())
    finally:
        proc.stdin.close()
        proc.wait()
        layer.close()
    return {"video": str(out / args.video), "frames": frames, "fps": fps, "size": f"{width}x{height}", "film_seconds": film_seconds,
            "render_seconds": round(time.monotonic() - start, 1), "rights": rights_of,
            "portraits_made": {c: {"made_in": m["made_in"], "seconds": m["seconds"]} for c, m in made.items()},
            "pool": [{"code": p.code, "person": p.person, "pairable": p.pairable, "detail": p.detail} for p in pool],
            "plan_portraits": plan.portraits, "plan_segments": plan.segments, "speed": plan.speed, "uncovered": plan.uncovered}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--case", type=int, required=True)
    parser.add_argument("--codes", nargs="+", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--video", required=True)
    parser.add_argument("--drawing-seconds", type=float, default=18.0)
    parser.add_argument("--stills", type=float, nargs="*", default=[])
    print(json.dumps(run(parser.parse_args()), indent=1))


if __name__ == "__main__":
    main()
