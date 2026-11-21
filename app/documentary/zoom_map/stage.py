"""The pipeline stage of the zoom maps: one shot per map beat of the visual plan, in the film's language.

A beat whose shot cannot be made is tried again (config zoom_map.limits stage_retries); when it still fails the stage fails and the film stops, resumable, with the
reason: no other map is put in its place. The owner is told (the film shows as stopped) and decides."""

from __future__ import annotations

import asyncio
import json
import logging

from sqlalchemy.orm import Session

from app.core.ai_config import ai_config
from app.core.concurrency import slot
from app.db.models import Case, VisualPlan
from app.documentary.zoom_map.shot import ZoomMapFailed, ZoomMapUnavailable, zoom_asset

log = logging.getLogger(__name__)


async def _make(db: Session, case: Case, language: str, info: dict, beat: str):
    attempt = 0
    while True:
        attempt += 1
        try:
            async with slot("render"):         # headless Chromium with software GL: as heavy as a film render, so one at a time with them
                return await zoom_asset(db, case, language, info)
        except ZoomMapUnavailable as e:
            limits = ai_config.zoom().limits
            attempts = int(limits["stage_retries"]) + 1
            log.warning("zoom map of %s (beat %s, %s) failed, attempt %s of %s: %s", info["place"], beat, language, attempt, attempts, e)
            if attempt == attempts:
                raise ZoomMapFailed(
                    f"The zoom map of {info['place']} (beat {beat}, {language}) could not be made after {attempts} attempts: {e}. "
                    "No other map is used in its place. Fix the cause (map data, network) and resume the film.") from e
            await asyncio.sleep(float(limits["stage_retry_wait_seconds"]))


async def render_zoom_maps(db: Session, case: Case, plan_row: VisualPlan, language: str) -> dict:
    if not (ai_config.zoom_map and ai_config.zoom_map.enabled):
        return {"skipped": True, "reason": "zoom maps are off"}
    plan = json.loads(plan_row.plan_json or "{}")
    made, seconds, size = [], 0.0, 0
    for pb in plan.get("beats") or []:
        for s in pb["shots"]:
            info = s.get("map_zoom")
            if s.get("command") != "SHOW_MAP" or not info:
                continue
            a = await _make(db, case, language, info, pb["beat_id"])
            spec = json.loads(a.spec_json or "{}")
            made.append({"beat": pb["beat_id"], "asset": a.asset_code, "place": info["place"],
                         "variant": spec["variant"], "render_seconds": spec["render_seconds"],
                         "bytes": spec["bytes"], "within_budget": spec["within_budget"]})
            seconds += spec["render_seconds"]
            size += spec["bytes"]
    return {"shots": made, "render_seconds": round(seconds, 1), "bytes": size}
