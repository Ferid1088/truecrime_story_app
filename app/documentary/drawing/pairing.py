"""Two portraits of one person drawn side by side (the dual mode, `drawing.dual` in config): which two photos make a pair, and how fast each is paced.

A pair is two photos of the same single person that may be drawn together: their rights allow the render and need no credit on screen
(`Portrait.pairable`), and they are not the same picture (their `difference` is at least `min_difference`). Among the photos that qualify the
owner's priority order stays: the first photo that is not drawn yet is the anchor and takes the best partner, by this order of preference,
(1) a partner not drawn before, (2) one drawn before, and when every photo has been drawn (3) the two best photos again. A photo is never excluded for having been drawn. Nothing here calls a provider; the looks are read from photos already in the case."""

from __future__ import annotations

from itertools import combinations
from pathlib import Path

import cv2
import numpy as np

from app.core.ai_config import ai_config
from app.documentary.drawing.portrait import CH, CW, PortraitDrawing


def look_of(photo: Path) -> tuple[float, ...]:
    """A small zero-mean, unit-length grey look at the part of the photo that is drawn (the same 4:5 window as the portrait)."""
    img = cv2.imread(str(photo), cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise ValueError(f"{photo} is not an image")
    h, w = img.shape
    crop_w = min(w, int(h * CW / CH))
    crop_h = int(crop_w * CH / CW)
    x0 = (w - crop_w) // 2
    y0 = max(0, min(h - crop_h, int(h * 0.45 - crop_h / 2)))
    cfg = ai_config.drawing_settings().dual
    small = cv2.resize(img[y0:y0 + crop_h, x0:x0 + crop_w], (cfg.look_width, cfg.look_height), interpolation=cv2.INTER_AREA)
    flat = small.astype(np.float64).ravel()
    flat -= flat.mean()
    norm = np.linalg.norm(flat)
    return tuple(float(v) for v in (flat / norm if norm > 1e-9 else flat))


def detail_of(photo: Path) -> float:
    """How much there is to draw in the photo: the share of the drawing window (as the portrait takes it, in the paper's tones) that is edge,
    the lines of hair, glasses, clothes and features an artist has to work. A plain portrait is low, a busy one high."""
    cfg = ai_config.drawing_settings().dual
    img = cv2.imread(str(photo))
    if img is None:
        raise ValueError(f"{photo} is not an image")
    grey = PortraitDrawing._crop(img)
    edges = cv2.Canny(cv2.GaussianBlur(grey, (0, 0), cfg.detail_blur), cfg.detail_edge_low, cfg.detail_edge_high)
    return float((edges > 0).mean())


def difference(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    """0 for the same picture, towards 1 for two pictures with nothing in common (one minus their correlation, never below 0)."""
    return max(0.0, 1.0 - float(np.dot(a, b)))


def paces(unit: list) -> list[float]:
    """How long each portrait of a drawing unit takes, as a share of the unit's time: 1 for a portrait alone. In a pair the more detailed
    portrait (more edge to draw, `detail_of`) takes the whole unit's time and the other takes its share of it, at least `1 - pace_spread`; so the unit
    still ends when the planner expects and the lighter portrait is done earlier, by its own detail, never held back to match. A portrait whose
    detail is not known is paced 1."""
    if len(unit) < 2 or any(p.detail is None or p.detail <= 0 for p in unit):
        return [1.0] * len(unit)
    spread = ai_config.drawing_settings().dual.pace_spread
    longest = max(p.detail for p in unit)
    return [max(p.detail / longest, 1.0 - spread) for p in unit]


def _can_pair(a, b) -> bool:
    return (a.pairable and b.pairable and a.person is not None and a.person == b.person and a.look is not None and b.look is not None
            and difference(a.look, b.look) >= ai_config.drawing_settings().dual.min_difference)


def choose(shown: list, used: set[str], anchor) -> tuple | None:
    """The pair to start now from the photos that may be shown, or None (the anchor is then drawn alone).

    With an `anchor` (the first photo not drawn yet) the partner is the best one that can be paired with it: not drawn before first, then
    drawn before; among equals the owner's priority, then the larger difference. With no anchor (every photo is drawn) the two best photos of
    one person are drawn again. The pair is returned in priority order."""
    if anchor is not None:
        partners = [p for p in shown if p.code != anchor.code and _can_pair(anchor, p)]
        if not partners:
            return None
        best = min(partners, key=lambda p: (p.code in used, p.priority, -difference(anchor.look, p.look)))
        return tuple(sorted((anchor, best), key=lambda p: p.priority))
    pairs = [(a, b) for a, b in combinations(sorted(shown, key=lambda p: p.priority), 2) if _can_pair(a, b)]
    if not pairs:
        return None
    return min(pairs, key=lambda ab: (ab[0].priority + ab[1].priority, -difference(ab[0].look, ab[1].look)))
