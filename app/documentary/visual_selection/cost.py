"""Cost awareness: what a generation is expected to cost, and which cheaper step serves the segment first."""

from __future__ import annotations

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db.models import ProviderCall
from app.documentary.visual_selection.settings import settings

# The order the planner asks, before it pays for a new image: reuse an existing original asset, keep the current visual, show a graphic
# instead of an image, a still with controlled camera motion instead of AI video, and only then a new image.
COST_STEPS = ("reuse_existing_asset", "keep_current_visual", "graphic_instead_of_image", "still_with_motion", "new_image")


def per_image_eur(db: Session | None = None, case_id: int | None = None) -> tuple[float, str]:
    """(EUR per image, source): the case's own measured average of the booked image calls when there are any, else the configured fallback."""
    if db is not None and case_id is not None:
        avg = (db.query(func.avg(ProviderCall.cost_eur)).filter(ProviderCall.case_id == case_id, ProviderCall.stage.like("image:%"),
                                                                ProviderCall.cost_eur.isnot(None), ProviderCall.is_test_data.is_(False)).scalar())
        if avg:
            return round(float(avg), 4), "case ledger average of image calls"
    return float(settings()["cost"]["fallback_eur_per_image"]), "configured fallback (no booked image call yet)"


def motion_for(category: str, index: int) -> str:
    """A controlled camera move for a still; the moves rotate so a run of reconstructions never repeats one pattern mechanically."""
    options = settings()["cost"]["motion_options"]
    pool = {"B": options[:3], "C": options[2:5], "D": options[3:]}.get(category) or options
    return pool[index % len(pool)]
