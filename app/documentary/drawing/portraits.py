"""The photos the owner chose for the pencil drawing, as the planner reads them: in priority order, with the first moment the film
may show each person (when their name has first been spoken) and, for a photo that cannot be drawn at all, the reason."""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app.core.ai_config import ai_config
from app.db.models import VisualAsset
from app.documentary import storage
from app.documentary.drawing import pairing
from app.documentary.drawing.plan import Portrait
from app.documentary.mvp import describe as DS
from app.documentary.production.picture_rules import NameForms, named_by
from app.documentary.visuals import rights
from app.documentary.visuals.usage import asset_facts

INJURY = re.compile(r"\b(injur\w*|wound\w*|blood\w*|bleeding|corpse|dead body|victim'?s body)\b", re.I)
NEVER = float("inf")


def first_named(slug: str, sentences: list[dict], names: NameForms | None = None) -> float:
    """The start of the first sentence that names this person, or never."""
    named = names.named_by if names else named_by
    return next((s["start"] for s in sorted(sentences, key=lambda s: s["start"])
                 if named(s.get("display") or s.get("speech") or "", slug)), NEVER)


def people_shown(asset: VisualAsset, person_keys: set[str]) -> list[str]:
    """The people of the case the photo shows: its card's people, else its own person entities."""
    keys = DS.people_of(asset) or list(asset_facts(asset)["entities"])
    return [k for k in dict.fromkeys(keys) if k in person_keys]


def earned_at(slug: str, sentences: list[dict], names: NameForms | None = None) -> float:
    """The first moment a portrait of this person may be shown: `portrait_lead_seconds` before their name is first spoken (never before 0), or never."""
    named = first_named(slug, sentences, names)
    return named if named == NEVER else max(named - ai_config.drawing_settings().portrait_lead_seconds, 0.0)


def pair_facts(asset: VisualAsset, person_keys: set[str]) -> dict:
    """What the dual mode needs of a photo: the one person it shows, whether its rights let it be drawn beside another photo (the render profile
    allows it, with the owner's approval where one is due, and no credit has to be on screen, which the drawing does not carry), its look,
    and how much there is to draw in it. A photo that cannot be read has no look and is drawn alone."""
    if not ai_config.drawing_settings().dual.enabled:
        return {}
    shown = people_shown(asset, person_keys)
    person = shown[0] if len(shown) == 1 else None
    pairable = person is not None and rights.usable(asset) and not rights.credit_on_screen(asset)
    facts: dict = {"person": person, "pairable": pairable}
    if not pairable:
        return facts
    try:
        photo = storage.resolve(asset.local_path)
        facts["look"], facts["detail"] = pairing.look_of(photo), pairing.detail_of(photo)
    except (OSError, ValueError):
        facts["pairable"] = False
        return facts
    return facts


def portrait_pool(db: Session, case_id: int, sentences: list[dict], person_keys: set[str], names: NameForms | None = None) -> list[Portrait]:
    """The owner's photos with a drawing priority, best first. A photo may start once every person it shows is within `portrait_lead_seconds` of being named."""
    pool = []
    for asset in (db.query(VisualAsset).filter(VisualAsset.case_id == case_id, VisualAsset.draw_priority.isnot(None))
                  .order_by(VisualAsset.draw_priority).all()):
        earned = max((earned_at(e, sentences, names) for e in people_shown(asset, person_keys)), default=0.0)
        refused = None
        if asset.asset_type != "photo":
            refused = "only a photo can be drawn"
        elif INJURY.search(DS.depicts(asset)):
            refused = "it shows an injury"
        pool.append(Portrait(asset.asset_code, asset.draw_priority, earned, refused, **pair_facts(asset, person_keys)))
    return pool


def record_of(portrait: Portrait) -> dict:
    """The planner's record of one photo of the pool (kept with the plan, read back by `service.check`)."""
    return {"code": portrait.code, "earned_from": None if portrait.earned_from == NEVER else round(portrait.earned_from, 3),
            "refused": portrait.refused, "person": portrait.person, "pairable": portrait.pairable,
            "look": None if portrait.look is None else [round(v, 4) for v in portrait.look], "detail": portrait.detail}


def from_record(row: dict, priority: int) -> Portrait:
    """The photo of the pool as `record_of` kept it, with the owner's current priority."""
    look = row.get("look")
    return Portrait(row["code"], priority, NEVER if row["earned_from"] is None else row["earned_from"], row["refused"],
                    row.get("person"), bool(row.get("pairable")), None if look is None else tuple(look), row.get("detail"))


def label(seconds: float) -> str:
    if seconds == NEVER:
        return "never"
    return f"{int(seconds // 60)}:{int(seconds % 60):02d}"


def person_keys(db: Session, case, plan_row) -> set[str]:
    """The entity keys of the case's people (from the needs plan this language's plan was made from)."""
    import json

    from app.db.models import VisualPlan
    from app.documentary.mvp.pipeline import entities_with_dossiers, requirements_of

    needs = db.get(VisualPlan, json.loads(plan_row.validation_json or "{}").get("mvp", {}).get("needs_plan_id") or 0)
    entities = entities_with_dossiers(db, case, requirements_of(needs)) if needs is not None else []
    return {e["key"] for e in entities if e.get("type") == "person"}


def no_portrait_message(language: str, gaps: list[dict], pool: list[Portrait]) -> str:
    """What the owner reads when a gap has no portrait that may be shown without a spoiler."""
    usable = [p for p in pool if p.refused is None]
    first = gaps[0]
    earliest = min(usable, key=lambda p: p.earned_from)
    return (f"Awaiting portrait choice: {len(gaps)} gap(s) of the {language} film have no portrait that may be shown without a spoiler "
            f"(the first at {label(first['start'])}). Of your {len(pool)} photos, none shows a person named in the film by then: "
            f"{label(first['start'])} comes before {earliest.code} (its person is named at {label(earliest.earned_from)}). "
            "Open Review pictures and give a photo of someone named earlier the drawing priority 1.")
