"""Transparency: the internal class of every visual, its localised on-screen label and whether the film's AI disclosure applies."""

from __future__ import annotations

from app.documentary.visual_selection.settings import LANGUAGES, settings
from app.documentary.visuals.generated import LABELS as EXISTING_LABELS

# The existing label of the film ("Illustrative image" ...) is reused as it is for symbolic visuals.
CATEGORY_CLASS = {"B": "EVIDENCE_BASED_RECONSTRUCTION", "C": "ILLUSTRATIVE_RECONSTRUCTION", "D": "SYMBOLIC_VISUALIZATION", "F": "ARTISTIC_PORTRAIT"}
TECHNIQUE_CLASS = {"timeline_or_date_card": "MAP_OR_TIMELINE", "zoom_map": "MAP_OR_TIMELINE", "document_card": "DOCUMENT_VISUALIZATION",
                   "quote_or_headline_card": "DOCUMENT_VISUALIZATION", "evidence_card": "INVESTIGATIVE_GRAPHIC", "board": "INVESTIGATIVE_GRAPHIC",
                   "photo_or_portrait_drawing": "ARTISTIC_PORTRAIT", "context_footage": "AUTHENTIC_ARCHIVAL_FOOTAGE"}


def transparency_class(category: str, technique: str | None = None, asset_kind: str = "photo") -> str:
    """The internal class of a visual: reconstructions and symbols by category, graphics by the technique, authentic material by its kind."""
    if category in CATEGORY_CLASS:
        return CATEGORY_CLASS[category]
    if category == "E":
        return TECHNIQUE_CLASS.get(technique or "", "INVESTIGATIVE_GRAPHIC")
    return "AUTHENTIC_ARCHIVAL_FOOTAGE" if asset_kind == "video" else "AUTHENTIC_CASE_IMAGE"


def label_text(label_key: str | None, language: str) -> str | None:
    if not label_key:
        return None
    table = EXISTING_LABELS[label_key] if label_key in EXISTING_LABELS else settings()["labels"][label_key]
    return table.get(language) or table["en"]


def disclosure(klass: str) -> dict:
    """{label_key, labels (every language), ai_disclosure}: what a visual of this class must show and declare."""
    rule = settings()["transparency"][klass]
    key = rule["label_key"]
    labels = {lang: label_text(key, lang) for lang in LANGUAGES} if key else {}
    return {"class": klass, "label_key": key, "labels": labels, "ai_disclosure": bool(rule["ai_disclosure"])}


def label_overlay(klass: str, language: str, start: float, end: float) -> dict | None:
    """The on-screen label of a generated visual in the existing overlay form (`kind` label), or None when the class carries none."""
    text = label_text(settings()["transparency"][klass]["label_key"], language)
    return {"kind": "label", "text": text, "start": round(start, 3), "end": round(end, 3)} if text else None


def needs_ai_disclosure(classes: list[str]) -> bool:
    """True when any visual of a film is AI-generated: the film's YouTube `containsSyntheticMedia` and the Shorts' disclosure gate then apply."""
    return any(settings()["transparency"][c]["ai_disclosure"] for c in classes)
