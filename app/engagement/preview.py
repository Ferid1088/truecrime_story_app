"""The owner's preview of the subscribe animation: the card over a neutral dark picture, encoded like the film (render settings of the config)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

from app.core.ai_config import ai_config
from app.engagement.overlay import EngagementOverlay


def neutral_ground(W: int, H: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> np.ndarray:
    """A plain dark gradient with a soft vignette: no picture of anything, so only the card is judged."""
    y = np.linspace(0.0, 1.0, H)[:, None, None]
    img = np.array(top, np.float32) * (1 - y) + np.array(bottom, np.float32) * y
    img = img * np.ones((H, W, 3), np.float32)
    yy, xx = np.mgrid[0:H, 0:W]
    d = np.sqrt(((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2)
    return np.clip(img * (1.0 - 0.25 * np.clip(d - 0.4, 0.0, 1.0))[..., None], 0, 255).astype(np.uint8)


def render_preview(language: str, kind: str, out: Path) -> dict:
    cfg = ai_config.engagement_settings()
    pv = cfg.preview
    lead = (pv.seconds - pv.animation_seconds) / 2
    script = {"language": language, "engagement": {"windows": [{"start": lead, "end": lead + pv.animation_seconds, "kind": kind}]}}
    overlay = EngagementOverlay(script, pv.width, pv.height)
    ground = neutral_ground(pv.width, pv.height, pv.ground_top, pv.ground_bottom)
    render = ai_config.render
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{pv.width}x{pv.height}", "-r", str(pv.fps), "-i", "-",
           "-c:v", "libx264", "-preset", render.preset, "-crf", str(render.crf), "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    frames = round(pv.seconds * pv.fps)
    for f in range(frames):
        proc.stdin.write(np.ascontiguousarray(overlay.apply(ground, f / pv.fps)).tobytes())
    proc.stdin.close()
    err = proc.stderr.read().decode(errors="replace")
    if proc.wait() != 0:
        raise RuntimeError(f"ffmpeg failed: {err[-300:]}")
    return {"path": str(out), "seconds": pv.seconds, "frames": frames, "width": pv.width, "height": pv.height}
