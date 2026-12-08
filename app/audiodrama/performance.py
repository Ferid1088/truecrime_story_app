"""The performance of a line: the screenplay marks where the delivery changes inside a sentence and where a sound that is no word stands
(`<unsure>ام... فکر می‌کنم <sure speed=1.15>مال آدمه. <sigh>`), this module reads the marks, resolves every segment's numbers from the config, and writes them back.
A marker names a delivery (config audiodrama.performance.deliveries) or a nonverbal sound (…nonverbal); numbers written on it (speed, stability, style) replace the delivery's."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from app.audiodrama.models import Line, Segment
from app.audiodrama.settings import AudioDramaConfig

MARKER = re.compile(r"<(?P<name>[a-z_]+)(?P<args>(?:\s+[a-z_]+=[0-9.]+)*)\s*>")
_ARG = re.compile(r"(?P<key>[a-z_]+)=(?P<value>[0-9.]+)")
_NUMBERS = ("speed", "stability", "style")


class PerformanceError(ValueError):
    pass


@dataclass
class Resolved:
    """A segment with every number settled."""

    kind: str
    text: str
    name: str
    speed: float
    stability: float
    style: float
    tag: str
    gap_before_s: float
    level_db: float


def has_markers(text: str) -> bool:
    return MARKER.search(text) is not None


def parse_markup(text: str, cfg: AudioDramaConfig) -> tuple[str, list[Segment]]:
    """(the spoken words, the segments) of a line's words with markers. The words are the segments' texts joined by one space; a marker that names nothing known, a number outside the
    config's limits or more segments than the config allows is an error."""
    perf = cfg.performance
    segments: list[Segment] = []
    pos, current = 0, perf.default_delivery
    numbers: dict[str, float] = {}

    def speech(chunk: str) -> None:
        chunk = chunk.strip()
        if chunk:
            segments.append(Segment(kind="speech", text=chunk, delivery=current, **numbers))

    for found in MARKER.finditer(text):
        speech(text[pos:found.start()])
        pos = found.end()
        name = found["name"]
        args = {m["key"]: float(m["value"]) for m in _ARG.finditer(found["args"] or "")}
        if name in perf.nonverbal:
            segments.append(Segment(kind="sound", delivery=name))
            continue
        if name not in perf.deliveries:
            raise PerformanceError(f"the marker <{name}> is neither a delivery nor a nonverbal sound")
        unknown = set(args) - set(_NUMBERS)
        if unknown:
            raise PerformanceError(f"<{name}> has unknown settings {sorted(unknown)}")
        current, numbers = name, args
        _check_limits(name, args, cfg)
    speech(text[pos:])
    if len(segments) > perf.max_segments_per_line:
        raise PerformanceError(f"a line has {len(segments)} segments, at most {perf.max_segments_per_line}")
    if not any(s.kind == "speech" for s in segments):
        raise PerformanceError("a line with markers needs words")
    return " ".join(s.text for s in segments if s.kind == "speech"), segments


def _check_limits(name: str, args: dict[str, float], cfg: AudioDramaConfig) -> None:
    perf = cfg.performance
    limits = {"speed": (perf.speed_min, perf.speed_max), "stability": (perf.stability_min, perf.stability_max), "style": (perf.style_min, perf.style_max)}
    for key, value in args.items():
        low, high = limits[key]
        if not low <= value <= high:
            raise PerformanceError(f"<{name} {key}={value:g}> is outside {low:g}..{high:g}")


def markup_text(segments: list[Segment]) -> str:
    """The words with their markers, as the screenplay writes them (the inverse of parse_markup)."""
    out: list[str] = []
    previous = None
    for seg in segments:
        if seg.kind == "sound":
            out.append(f"<{seg.delivery}>")
            continue
        args = "".join(f" {k}={getattr(seg, k):g}" for k in _NUMBERS if getattr(seg, k) is not None)
        marker = (seg.delivery, args)
        out.append((f"<{seg.delivery}{args}>" if marker != previous else "") + seg.text)
        previous = marker
    return " ".join(out)


def resolve(line: Line, cfg: AudioDramaConfig, first_tag: str = "") -> list[Resolved]:
    """The segments of a line with their numbers (a plain line is one segment of the default delivery). `first_tag` (the header's audio tag) goes to the first speech segment that has no tag of its own."""
    perf = cfg.performance
    segments = line.segments or [Segment(kind="speech", text=line.text, delivery=perf.default_delivery)]
    out: list[Resolved] = []
    tagged = False
    for seg in segments:
        if seg.kind == "sound":
            out.append(Resolved("sound", "", seg.delivery, 1.0, 0.0, 0.0, "", 0.0, 0.0))
            continue
        d = perf.deliveries[seg.delivery]
        tag = cfg.audio_tags.tags[d.tag] if d.tag else ""
        if not tag and first_tag and not tagged:
            tag = first_tag
        tagged = tagged or bool(tag)
        gap = d.gap_before_s if any(r.kind == "speech" for r in out) else 0.0
        out.append(Resolved("speech", seg.text, seg.delivery, seg.speed if seg.speed is not None else d.speed, seg.stability if seg.stability is not None else d.stability,
                            seg.style if seg.style is not None else d.style, tag, gap, d.level_db))
    return out


def level_offset_db(line: Line, cfg: AudioDramaConfig) -> float:
    """The loudness a line's deliveries ask for (a whisper under a shout), as the mean of its speech segments weighted by their words: the take is normalised to the target loudness as a whole, this
    puts its place back (the levels inside the line are already in the take)."""
    parts = [p for p in resolve(line, cfg) if p.kind == "speech"]
    words = sum(len(p.text.split()) for p in parts)
    return sum(p.level_db * len(p.text.split()) for p in parts) / words if words else 0.0


def config_fingerprint(cfg: AudioDramaConfig) -> str:
    """A hash of everything in the config that changes how a marked line sounds (a change of a delivery's numbers makes new takes, never silently the old ones)."""
    perf = cfg.performance
    data = {"d": {k: v.model_dump() for k, v in perf.deliveries.items()}, "g": [perf.segment_gap_default_s, perf.segment_crossfade_s, perf.segment_lead_pad_s, perf.segment_tail_pad_s],
            "n": {k: v.model_dump() for k, v in perf.nonverbal.items()}, "t": cfg.audio_tags.tags, "p": [perf.language_tempo, perf.speed_floor, perf.speed_cap]}
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:10]


_ELLIPSIS = re.compile(r"…")


def filler_pattern(cfg: AudioDramaConfig, language: str) -> re.Pattern | None:
    """The regular expression of a language's fillers (config performance.fillers), or None when the language has none yet."""
    fillers = cfg.performance.fillers.get(language, [])
    if not fillers:
        return None
    def form(text: str) -> str:
        text = _ELLIPSIS.sub("...", text)
        return re.escape(text[:-3]) + r"(?:\.\.\.|,)" if text.endswith("...") else re.escape(text)        # a filler is spoken the same with its dots or its comma

    return re.compile("(?<![\\w\u200c])(?:" + "|".join(form(f.text) for f in fillers) + ")", re.IGNORECASE)


def count_fillers(text: str, cfg: AudioDramaConfig, language: str) -> int:
    """How many fillers of the language's table stand in the words (the table's spelling, the ellipsis as «...» or «…»)."""
    pattern = filler_pattern(cfg, language)
    return len(pattern.findall(_ELLIPSIS.sub("...", text))) if pattern else 0


def filler_target(profile: dict[str, float], cfg: AudioDramaConfig) -> float:
    """The fillers per 100 words a character with this profile is expected to use over the whole piece."""
    rate = cfg.performance.filler_rate
    return rate.base_per_100_words + rate.per_hesitation * profile.get("hesitation_behavior", 0.5)
