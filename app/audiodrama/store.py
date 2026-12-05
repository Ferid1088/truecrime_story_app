"""A drama plan as JSON, so that the director's decisions are kept (and can be edited by hand) next to the screenplay."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from app.audiodrama.models import DramaPlan, Interaction, SoundSpec
from app.audiodrama.vocab import InteractionType


def plan_to_dict(plan: DramaPlan) -> dict:
    return {"interactions": [{**asdict(i), "type": i.type.value} for i in plan.interactions.values()],
            "sounds": [asdict(s) for s in plan.sounds.values()], "profiles": plan.profiles, "positions": plan.positions}


def plan_from_dict(data: dict) -> DramaPlan:
    return DramaPlan(
        interactions={row["line_id"]: Interaction(**{**row, "type": InteractionType(row["type"])}) for row in data.get("interactions", [])},
        sounds={row["cue_id"]: SoundSpec(**row) for row in data.get("sounds", [])},
        profiles=data.get("profiles", {}), positions=data.get("positions", {}))


def save_plan(plan: DramaPlan, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(plan_to_dict(plan), ensure_ascii=False, indent=1), encoding="utf-8")


def load_plan(path: Path) -> DramaPlan:
    return plan_from_dict(json.loads(path.read_text(encoding="utf-8")))
