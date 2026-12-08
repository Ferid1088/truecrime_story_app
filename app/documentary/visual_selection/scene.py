"""The neutral scene brief of a reconstruction: what the image model is told about the place. Built from the segment's setting, region, date and verified
details by vocabulary, never by copying sentences, so that no person's name, no event and no evidence reaches the prompt. A specific place is named only by an
evidence-based reconstruction (B); an illustrative one (C) and a symbolic one (D) describe a representative place of the region."""

from __future__ import annotations

import re

from app.documentary.visual_selection.model import Segment
from app.documentary.visual_selection.settings import settings

MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december"
MONTH = re.compile(rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?({MONTHS})\b|\b({MONTHS})\s+\d{{1,2}}\b", re.I)    # a dated month, not the verb "may"


def neutral_setting(setting: str, person_names: list[str]) -> str:
    """The setting without any person's name ("<Name>'s flat" -> "a flat")."""
    out = setting
    for name in person_names:
        for token in [name, *[t for t in name.split() if len(t) > 2]]:
            out = re.sub(rf"\b{re.escape(token)}(?:'s|’s)?\b", "a", out, flags=re.I)
    return re.sub(r"\ba(\s+a)+\b", "a", re.sub(r"\s+", " ", out)).strip(" ,")


def place_phrases(setting: str) -> list[str]:
    """The kinds of picture of this kind of place (the outside, a doorway, an empty room ...): later pictures of the same place take the next one."""
    cfg = settings()["scene"]
    low = setting.lower()
    return next((phrases for key, phrases in cfg["place_descriptors"].items() if re.search(rf"\b{key}s?\b", low)), [cfg["default_place"]])


def place_phrase(setting: str, variant: int = 0) -> str:
    phrases = place_phrases(setting)
    return phrases[variant % len(phrases)]


def capacity(setting: str | None) -> int:
    """How many different pictures a place (or, with no place, the symbols) can have before one repeats: every phrase seen from every angle."""
    cfg = settings()
    return len(cfg["scene"]["symbols"]) if not setting else len(place_phrases(setting)) * len(cfg["fill"]["angles"])


def documented(segment: Segment) -> bool:
    """The evidence itself describes the kind of place (a flat, a park, a river ...), not only names it: the condition of an evidence-based reconstruction."""
    text = " ".join(segment.verified_details).lower().replace((segment.setting or "\0").lower(), " ")
    return any(re.search(rf"\b{key}s?\b", text) for key in settings()["scene"]["place_descriptors"])


def mentions_place(text: str) -> str | None:
    """The kind of place the spoken words name (a flat, a river, a court ...), the first by its place in the text; None when they name none."""
    low = text.lower()
    hits = [(m.start(), key) for key in settings()["scene"]["place_descriptors"] if (m := re.search(rf"\b{key}s?\b", low))]
    return min(hits)[1] if hits else None


def region_of(location: str | None) -> str:
    parts = [p.strip() for p in (location or "").split(",") if p.strip()]
    n = settings()["scene"]["region_parts"]
    return ", ".join(parts[-n - 1:-1]) if len(parts) > n else ", ".join(parts)


def brief(segment: Segment, category: str, person_names: list[str], region: str) -> dict:
    """{prompt_setting, conditions, assumptions}: B names the place; C and D only describe a representative one in the region."""
    cfg = settings()["scene"]
    phrase = place_phrase(segment.setting or "", segment.variant)
    angle = None
    if segment.setting and segment.variant >= len(place_phrases(segment.setting)):
        angles = settings()["fill"]["angles"]
        angle = angles[(segment.variant // len(place_phrases(segment.setting))) % len(angles)]
    text = " ".join(segment.verified_details + [segment.summary]).lower()
    time = next((v for k, v in cfg["time_descriptors"].items() if k in text), None)
    found = MONTH.search(f"{segment.date_text or ''} {text}")
    month = (found.group(1) or found.group(2)).lower() if found else None
    season = cfg["season_by_month"].get(month) if month else None
    assumptions = []
    if season:
        assumptions.append(f"season and foliage assumed from the month ({month}); weather unknown")
    if category == "D":
        symbols = cfg["symbols"]
        place = symbols[(int(re.sub(r"\D", "", segment.segment_id) or 0) + segment.variant) % len(symbols)]
    elif category == "B":
        named = neutral_setting(segment.setting or "", person_names)
        specific = f" ({named})" if named == segment.setting else ""         # a place named after a person stays unnamed
        place = f"{phrase.capitalize()}{specific} in {region}" if region else phrase.capitalize()
    else:
        place = f"{phrase.capitalize()} in {region}, a representative view, not a specific real place" if region else phrase.capitalize()
    return {"angle": angle, "prompt_setting": place, "conditions": ", ".join(x for x in (time, season) if x) or "overcast, ordinary daylight", "assumptions": assumptions}
