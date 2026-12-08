"""The subscribe animation: a quiet card over the running pictures, drawn by the film renderer frame by frame (render/engine.py).

The card is the channel's logo (the language's logo file, the same one the corner logo uses), a large headline, a thin gold line that draws
itself under it and a short second line, on a soft dark feathered scrim so it reads over any picture. It fades in and out slowly and rises a few
pixels while it fades in. No movement besides that, no sound, no flash; the pictures underneath keep running. Sizes are fractions of the frame
height, so the type is the same share of the picture on every screen; it is set large for a television seen from a sofa.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from app.core.ai_config import ai_config
from app.documentary.render.logo import _bug, ease, logo_path
from app.documentary.visuals.typography import RTL, draw_text, font, text_width
from app.engagement.settings import Animation

HEADLINE = "headline"
SUBLINE = "subline"


@dataclass
class _Card:
    box: tuple[int, int, int, int]
    rgb: np.ndarray
    alpha: np.ndarray
    scrim: np.ndarray
    line: tuple[int, int, int, int]          # x0, y, x1, thickness: the gold line at full length, in card-box coordinates


def _brand(language: str) -> str:
    return ai_config.channels[language].name


def build_card(language: str, kind: str, W: int, H: int, anim: Animation | None = None) -> _Card:
    cfg = ai_config.engagement_settings()
    anim = anim or cfg.animation
    words = cfg.wording_for(language).visual
    headline = words.headline.format(brand=_brand(language))
    subline = words.closing_subline if kind == "closing" else words.subline
    rtl = language in RTL
    fh, fs = font(language, "serif", "bold", round(H * anim.headline_height_fraction)), font(language, "sans", "regular", round(H * anim.subline_height_fraction))
    hw, sw = text_width(headline, fh, language), text_width(subline, fs, language)
    gap, pad = round(H * 0.03), round(H * 0.045)
    path = logo_path(language)
    logo_rgb = logo_a = None
    logo_w = 0
    if path is not None:
        logo_rgb, logo_a = _bug(str(path), round(H * anim.logo_height_fraction), ai_config.branding_settings().logo.black_key_below, 0.0)
        logo_w = logo_a.shape[1]
    text_w = max(hw, sw)
    lh = round(fh.size * 1.25)
    width = pad * 2 + logo_w + (gap if logo_w else 0) + text_w
    height = max(pad * 2 + lh + round(H * 0.018) + round(fs.size * 1.4), pad * 2 + (logo_a.shape[0] if logo_a is not None else 0))
    margin_x = round(W * anim.anchor_x_fraction)
    x = W - margin_x - width if rtl else margin_x
    y = round(H * anim.anchor_y_fraction - height / 2)
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    text_x0 = pad if rtl else pad + logo_w + (gap if logo_w else 0)
    ty = (height - (lh + round(H * 0.018) + round(fs.size * 1.4))) // 2
    anchor_x = lambda w: text_x0 + (text_w - w if rtl else 0)    # noqa: E731
    shadow = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    for dr, text, f, xx, yy in ((sd, headline, fh, anchor_x(hw), ty), (sd, subline, fs, anchor_x(sw), ty + lh + round(H * 0.018))):
        draw_text(dr, (xx, yy), text, f, language, fill=(0, 0, 0, 255))
    shadow = shadow.filter(ImageFilter.GaussianBlur(round(H * 0.006)))
    layer = Image.alpha_composite(layer, shadow)
    d = ImageDraw.Draw(layer)
    draw_text(d, (anchor_x(hw), ty), headline, fh, language, fill=(*anim.text_colour, 255))
    draw_text(d, (anchor_x(sw), ty + lh + round(H * 0.018)), subline, fs, language, fill=(*anim.accent_colour, 255))
    if logo_rgb is not None:
        lx = width - pad - logo_w if rtl else pad
        ly = (height - logo_a.shape[0]) // 2
        patch = Image.fromarray(np.dstack([logo_rgb.astype(np.uint8), (logo_a * 255).astype(np.uint8)]), "RGBA")
        layer.alpha_composite(patch, (lx, ly))
    arr = np.asarray(layer, dtype=np.float32)
    reach = round(H * anim.scrim_feather_fraction)                  # how far the soft edge reaches beyond the card
    scrim = Image.new("L", (width + 2 * reach, height + 2 * reach), 0)
    ImageDraw.Draw(scrim).rounded_rectangle((reach, reach, reach + width, reach + height), radius=pad, fill=255)
    scrim = np.asarray(scrim.filter(ImageFilter.GaussianBlur(reach / 2.5)), dtype=np.float32) / 255.0 * anim.scrim_alpha
    line_y = ty + lh + round(H * 0.004)
    return _Card((x, y, x + width, y + height), arr[..., :3], arr[..., 3:] / 255.0, scrim,
                 (text_x0 + (text_w - hw if rtl else 0), line_y, hw, max(2, round(H * 0.0035))))


def _blend(frame: np.ndarray, rgb: np.ndarray, alpha: np.ndarray, x: int, y: int) -> None:
    h, w = alpha.shape[:2]
    y0, x0 = max(y, 0), max(x, 0)
    y1, x1 = min(y + h, frame.shape[0]), min(x + w, frame.shape[1])
    if y1 <= y0 or x1 <= x0:
        return
    a = alpha[y0 - y:y1 - y, x0 - x:x1 - x]
    c = rgb[y0 - y:y1 - y, x0 - x:x1 - x] if rgb.ndim == 3 else rgb
    region = frame[y0:y1, x0:x1].astype(np.float32)
    frame[y0:y1, x0:x1] = (region * (1 - a) + c * a).astype(np.uint8)


class EngagementOverlay:
    """Composites the planned cards into frames. `script["engagement"]["windows"]`: [{start, end, kind}] in film seconds (timeline.Placed)."""

    def __init__(self, script: dict, W: int, H: int):
        self.cfg = ai_config.engagement_settings()
        self.anim = self.cfg.animation
        self.W, self.H = W, H
        self.language = script.get("language") or "en"
        windows = (script.get("engagement") or {}).get("windows") or []
        self.windows = sorted(((float(w["start"]), float(w["end"]), w["kind"]) for w in windows), key=lambda w: w[0]) if self.cfg.enabled else []
        self.cards: dict[str, _Card] = {}

    def card(self, kind: str) -> _Card:
        if kind not in self.cards:
            self.cards[kind] = build_card(self.language, kind, self.W, self.H)
        return self.cards[kind]

    def fade(self, t: float, start: float, end: float) -> float:
        a = self.anim
        return ease(min(1.0, max(0.0, (t - start) / a.fade_in_seconds), max(0.0, (end - t) / a.fade_out_seconds))) if start <= t < end else 0.0

    def apply(self, frame: np.ndarray, t: float) -> np.ndarray:
        for start, end, kind in self.windows:
            if start > t:
                break
            fade = self.fade(t, start, end)
            if fade > 0.0:
                return self.draw(frame, kind, fade, t - start)
        return frame

    def draw(self, frame: np.ndarray, kind: str, fade: float, since: float) -> np.ndarray:
        a, card = self.anim, self.card(kind)
        out = frame.copy()
        x0, y0, _, _ = card.box
        pad_x, pad_y = (card.scrim.shape[1] - card.alpha.shape[1]) // 2, (card.scrim.shape[0] - card.alpha.shape[0]) // 2
        rise = round(a.rise_pixels * (1.0 - min(1.0, since / a.fade_in_seconds)))
        y0 += rise
        _blend(out, np.zeros(3, np.float32), card.scrim[..., None] * fade, x0 - pad_x, y0 - pad_y)
        _blend(out, card.rgb, card.alpha * (a.opacity * fade), x0, y0)
        lx, ly, lw, th = card.line
        drawn = round(lw * ease(min(1.0, max(0.0, since - 0.4) / a.line_draw_seconds)))
        if drawn > 0:
            line = np.ones((th, drawn, 1), np.float32) * a.opacity * fade
            colour = np.broadcast_to(np.array(a.accent_colour, np.float32), (th, drawn, 3))
            _blend(out, colour, line, x0 + (lx if card.box[0] < self.W // 2 else lx + lw - drawn), y0 + ly)
        return out
