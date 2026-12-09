"""Step 8 - visual selection and direction. For every beat the narration is cut into slots at sentence
boundaries; approved items fill the slots (the scene-director agent chooses, deterministic rules validate
and fill what it leaves). The result is the declarative visual plan the production script compiles."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.agents.runner import run_agent
from app.core.ai_config import ai_config
from app.db.models import (
    Case,
    EditorialBlueprint,
    MvpCandidate,
    MvpRequirement,
    RevealNode,
    VisualAsset,
    VisualPlan,
)
from app.documentary.mvp import crime_maps as CM
from app.documentary.mvp import crime_scenes as CS
from app.documentary.mvp import describe as DS
from app.documentary.mvp import moments as MC
from app.documentary.mvp import neighbours as NC
from app.documentary.mvp import satisfy as SA
from app.documentary.mvp import timing as TM
from app.documentary.mvp.coverage import counted_requirements
from app.documentary import names as NS
from app.documentary.production.picture_rules import NameForms, mentions
from app.documentary.mvp.needs import fold
from app.documentary.visual_selection.gates import PersonGate, sweep_gaps
from app.documentary.visuals.usage import UsageTracker, asset_facts
from app.providers.generation import get_generation_provider
from app.providers.generation.base import GenerationError
from app.services.tracking import stamp_run, track_run

log = logging.getLogger(__name__)

PHOTO_MOTIONS = ("SLOW_PUSH", "PAN_LEFT", "SLOW_PULL", "PAN_RIGHT")
ROLE_RANK = {"evidence": 0, "context": 1, "illustration": 2}
Director = Callable[[Case, dict, list[dict], list[dict]], Awaitable[list[dict]]]


@dataclass
class Item:
    """An approved library asset usable in a beat."""

    asset: VisualAsset
    role: str
    entity: str | None
    rank: int
    serves: list[str] = field(default_factory=list)      # requirement keys this item is approved for
    moment: dict | None = None                           # a clip cut for one bare moment (mvp/moments.py)

    @property
    def code(self) -> str:
        return self.asset.asset_code

    @property
    def people(self) -> list[str]:
        """The case's people the picture's card says it shows (the picture's own entity first)."""
        return list(dict.fromkeys(plain_key(e) for e in ([self.entity] if self.entity else []) + DS.people_of(self.asset)))

    @property
    def clip_seconds(self) -> float | None:
        if self.asset.asset_type != "video":
            return None
        lo = float(self.asset.clip_start or 0.0)
        hi = self.asset.clip_end if self.asset.clip_end is not None else self.asset.duration_seconds
        return float(hi) - lo if hi is not None else None


def card_tail(window: dict) -> float:
    """The silence at the end of a beat's slot that is long enough for a chapter or title card to be laid in it."""
    spoken_to = max((s["end"] for s in window["sentences"]), default=window["start"])
    silence = window["end"] - spoken_to
    return silence if silence >= ai_config.chapters.min_card_seconds else 0.0


def beat_windows(manifest: dict) -> list[dict]:
    """Each beat's slot of the timeline, exactly as the production script cuts it: from its own start
    (the first from 0) to the next beat's start (the last to the end), with its timed sentences."""
    from app.documentary.music import beat_spans_of

    spans = beat_spans_of(manifest)
    duration = float(manifest.get("duration_seconds") or 0.0)
    sentences = manifest["timeline"].get("sentences") or []
    out = []
    for i, span in enumerate(spans):
        start = 0.0 if i == 0 else span["start"]
        end = spans[i + 1]["start"] if i + 1 < len(spans) else duration
        inside = [s for s in sentences if start - 0.01 <= s["start"] < end - 0.01]
        out.append({"beat_id": span["beat_id"], "start": start, "end": end, "sentences": inside})
    return out


def make_slots(window: dict) -> list[dict]:
    """Cut a beat into slots at sentence ends: no longer than max_still, near the target length, and
    never shorter than min_seconds (a short tail folds into the slot before it)."""
    cfg = ai_config.mvp().shots
    length = window["end"] - window["start"]
    if length <= 0.05:
        return []
    target = max(min(60.0 / cfg.target_shots_per_minute, cfg.max_still_seconds), cfg.min_seconds)
    marks = [min(max(s["end"], window["start"]), window["end"]) for s in window["sentences"]]
    slots, begin, first = [], window["start"], 0
    for index, mark in enumerate(marks):
        last = index == len(marks) - 1
        if (mark - begin >= target or last) and mark - begin > 0.0:
            slots.append({"from": first, "to": index, "start": begin, "end": window["end"] if last else mark})
            begin, first = mark, index + 1
    if not slots:
        slots = [{"from": 0, "to": max(len(marks) - 1, 0), "start": window["start"], "end": window["end"]}]
    slots[-1]["end"] = window["end"]
    # a slot over max_still is split in equal parts: the picture changes, the sentence continues
    split: list[dict] = []
    for slot in slots:
        dur = slot["end"] - slot["start"]
        parts = max(1, math.ceil(dur / cfg.max_still_seconds))
        for k in range(parts):
            a = slot["start"] + dur * k / parts
            b = slot["start"] + dur * (k + 1) / parts
            split.append({**slot, "start": a, "end": b})
    merged: list[dict] = []
    for slot in split:
        if merged and slot["end"] - slot["start"] < cfg.min_seconds:
            merged[-1]["end"] = slot["end"]
        else:
            merged.append(slot)
    return merged


def reference_items(db: Session, plan: VisualPlan) -> dict[str, list[Item]]:
    """The items of a film in a language other than English: those approved in the English film's plan, given to this film's beats by their
    place in the story. What the English plan approved case-wide stays case-wide. Nothing of this plan's own is added."""
    from app.documentary.mvp import reference as REF

    english = REF.english_needs_plan(db, plan.case_id)
    if english is None:
        return {}
    mine = db.get(EditorialBlueprint, plan.blueprint_id)
    theirs = db.get(EditorialBlueprint, english.blueprint_id)
    english_items = approved_items(db, english)
    english_spans = REF.beat_spans(theirs.blueprint_json)
    out: dict[str, list[Item]] = {CASE_WIDE: list(english_items.get(CASE_WIDE, []))}
    for beat, span in REF.beat_spans(mine.blueprint_json).items():
        seen: set[int] = set()
        for source in REF.matching_beats(span, english_spans):
            for item in english_items.get(source, []):
                if item.asset.id not in seen:
                    seen.add(item.asset.id)
                    out.setdefault(beat, []).append(Item(item.asset, item.role, item.entity, item.rank, [], item.moment))
    return {key: items for key, items in out.items() if items}


def _film_allowed(db: Session, plan: VisualPlan) -> Callable[[VisualAsset], bool]:
    """The hard gates of the pictures a film may use: what the owner saw when he approved (items added later wait for his approval), and videos only when they are
    provably about the case and, when they show people, tied to it (visual_selection/gates.py)."""
    from app.documentary.mvp import visual_gate as VG
    from app.documentary.visual_selection import gates

    unseen = {a.id for a in VG.unseen_items(db, plan.case_id)}
    entities = json.loads(plan.requirements_json or "{}").get("entities") or []
    verdicts: dict[int, bool] = {}

    def allowed(asset: VisualAsset) -> bool:
        if asset.id in unseen:
            return False
        if asset.asset_type == "video" and asset.provider != "generated":
            if asset.id not in verdicts:
                verdicts[asset.id] = gates.video_verdict(db, asset, entities)[0]
            return verdicts[asset.id]
        return True

    return allowed


def approved_items(db: Session, plan: VisualPlan) -> dict[str, list[Item]]:
    """beat_id -> approved items, evidence before context, best priority first, deduplicated. A film in a language other than English has
    only what the English film's plan approved (mvp/reference.py)."""
    from app.documentary.mvp import reference as REF

    if REF.is_reference_film(db, plan):
        return reference_items(db, plan)
    priority = {"high": 0, "medium": 1, "low": 2}
    rows = (db.query(MvpCandidate, MvpRequirement)
            .join(MvpRequirement, MvpRequirement.id == MvpCandidate.requirement_id)
            .filter(MvpRequirement.visual_plan_id == plan.id, MvpCandidate.final_status == "approved")
            .order_by(MvpCandidate.id)             # a total order: items of equal priority and role keep the order they were approved in, whatever the database returns
            .all())
    out: dict[str, list[Item]] = {}
    allowed = _film_allowed(db, plan)
    for cand, req in sorted(rows, key=lambda x: (priority[x[1].priority], ROLE_RANK.get(x[0].role or "", 3))):
        asset = db.get(VisualAsset, cand.visual_asset_id)
        if asset is None or asset.local_path is None or not allowed(asset):
            continue
        existing = next((i for i in out.get(req.beat_id, []) if i.asset.id == asset.id), None)
        if existing is not None:
            existing.serves.append(req.requirement_key)
            continue
        moment = json.loads(req.spec_json or "{}").get("moment") if req.function == "moment" else None
        out.setdefault(req.beat_id, []).append(
            Item(asset, cand.role or "context", req.entity_key, priority[req.priority] * 3
                 + ROLE_RANK.get(cand.role or "", 3), [req.requirement_key], moment))
    case_wide = earlier_approvals(db, plan, out)
    if case_wide:
        out[CASE_WIDE] = case_wide
    return out


def plain_key(entity: str) -> str:
    """An entity key without the prefix an earlier planning round gave it ('ent_jill_smith' is 'jill_smith')."""
    return entity[4:] if entity.startswith("ent_") else entity


def readable(entity: str | None) -> str | None:
    """An entity key as a name the director reads ('ent_jill_smith' -> 'Jill Smith')."""
    if not entity:
        return None
    return " ".join(p.capitalize() for p in entity.split("_") if p and p != "ent")


CASE_WIDE = "*"        # the key of the approved pictures that belong to no beat of this plan (approved in an earlier round)


def earlier_approvals(db: Session, plan: VisualPlan, here: dict[str, list[Item]]) -> list[Item]:
    """Pictures approved in an earlier planning round of the case that this plan has no approval for. An approval is a decision about
    the picture, not about one round's requirement: the owner's review lists them all, so the planner may use them too (it shows
    them where the words name their person or place, or where they relate to a bare moment). A picture the owner rejected last, or
    that this plan judged and refused, is left out. Only plans made for an English story count: the English film's approvals are the
    ones every film may use."""
    from app.documentary.mvp import reference as REF
    from app.documentary.mvp import verify as VF

    have = {i.asset.id for group in here.values() for i in group}
    rows = (db.query(MvpCandidate, MvpRequirement).join(MvpRequirement, MvpRequirement.id == MvpCandidate.requirement_id)
            .filter(MvpRequirement.case_id == plan.case_id,
                    MvpRequirement.visual_plan_id.in_(REF.english_plan_ids(db, plan.case_id) | {plan.id})).all())
    by_asset: dict[int, list[tuple[MvpCandidate, MvpRequirement]]] = {}
    for cand, req in rows:
        by_asset.setdefault(cand.visual_asset_id, []).append((cand, req))
    out: list[Item] = []
    allowed = _film_allowed(db, plan)
    for asset_id, entries in by_asset.items():
        if asset_id in have:
            continue
        owned = [c for c, _ in entries if VF.owner_settled(c) is not None]
        if owned and VF.owner_settled(max(owned, key=lambda c: c.updated_at)) == "rejected":
            continue
        approved = [(c, r) for c, r in entries if c.final_status == "approved" and not VF.is_duplicate(c)]
        if not approved:
            continue
        judged_here = any(r.visual_plan_id == plan.id for _, r in entries)
        if judged_here and not any(VF.owner_settled(c) == "approved" for c, _ in approved):
            continue                       # this plan looked at the picture and did not approve it
        cand, req = approved[0]
        asset = db.get(VisualAsset, asset_id)
        if asset is None or asset.local_path is None or req.function == "moment" or not allowed(asset):
            continue
        out.append(Item(asset, cand.role or "context", req.entity_key, 9, []))
    return out


def _is_person(item: Item) -> bool:
    return asset_facts(item.asset).get("entity_type") == "person"


def first_mentions_in(hints: list[dict], window: dict) -> dict[str, str]:
    """{photo code: person's name} for the persons the text names for the first time inside this beat, from the inspector's table."""
    return {h["asset"]: h["person_name"] for h in hints if window["start"] <= h["mention_start"] < window["end"]}


def named_in_text(items: dict[str, list[Item]], pool: list[Item], text: str, names: NameForms | None = None) -> list[Item]:
    """The approved items of a person or place that the beat's own words name, approved for other beats (the beat's pool holds
    only what was approved for the beat's requirements): the director may show them where the name is spoken."""
    have = {i.code for i in pool}
    out: list[Item] = []
    for group in items.values():
        for item in group:
            if item.code in have or not any((names.mentions if names else mentions)(text, e, _is_person(item) or e != item.entity) for e in item.people):
                continue
            have.add(item.code)
            out.append(item)
    return out


def requirement_first(pool: list[Item]) -> list[Item]:
    """The beat's items ordered so every requirement gets one of its pictures before any requirement
    gets a second: the best item per requirement (most important requirement first), then the rest."""
    first: list[Item] = []
    seen: set[str] = set()
    for item in sorted(pool, key=lambda i: i.rank):
        keys = [k for k in item.serves if k not in seen]
        if keys:
            first.append(item)
            seen.update(item.serves)
    return first + [i for i in sorted(pool, key=lambda i: i.rank) if i not in first]



def reveal_blocked(db: Session, graph_id: int | None, beat_order: dict[str, int], beat_id: str,
                   asset: VisualAsset) -> bool:
    """True when the asset would show something the story has not told yet at this beat: a label of its story timing
    (mvp/timing.py), or a graph node that a later beat first reveals."""
    if TM.blocks(asset, beat_order, beat_id):
        return True
    if graph_id is None:
        return False
    facts = json.loads(asset.reveals_json or "[]")
    if not facts:
        return False
    nodes = {n.node_key: n.first_revealed_beat_id for n in db.query(RevealNode).filter(
        RevealNode.graph_id == graph_id, RevealNode.node_key.in_(facts))}
    return any(beat_order.get(first, 0) > beat_order[beat_id] for first in nodes.values())


STOP = {"the", "and", "that", "was", "were", "his", "her", "had", "has", "with", "for", "from", "this",
        "they", "them", "she", "him", "but", "not", "are", "who", "when", "then", "than", "into", "over",
        "after", "before", "said", "would", "could", "which", "their", "there", "been", "also", "about"}


def content_words(text: str) -> set[str]:
    return {w for w in fold(text or "").split() if len(w) > 2 and w not in STOP}


def related(item: Item, sentence_text: str, names: dict[str, set[str]]) -> bool:
    """Whether the words spoken over a slot are about what the picture shows: the entity the picture was
    approved for is named in them, or at least two content words of its verified description are."""
    spoken = content_words(sentence_text)
    if item.entity and names.get(item.entity, set()) & spoken:
        return True
    noted = content_words(item.asset.owner_note or "")
    if noted and len(noted & spoken) >= min(2, len(noted)):          # what the owner wrote about it
        return True
    return len(content_words(item.asset.description or "") & spoken) >= 2


def fits(item: Item, seconds: float) -> bool:
    length = item.clip_seconds
    return length is None or length >= seconds - 0.5


def baseline_assign(slots: list[dict], pool: list[Item], tracker: UsageTracker,
                    extra: list[Item], about: Callable[[Item, dict], bool] | None = None) -> list[Item | None]:
    """Fill slots in order from the beat's pool, then from related approved items. An item is taken only if it
    has not been shown yet and the words over the slot are about it (`about`); otherwise the slot stays empty for
    a factual graphic. A picture is shown again only as the last resort (`repeat_for_gaps`)."""
    taken: set[str] = set()
    chosen: list[Item | None] = []
    for slot in slots:
        seconds = slot["end"] - slot["start"]
        pick = next((c for c in pool + extra if c.code not in taken and fits(c, seconds)
                     and tracker.appearances(c.code) == 0
                     and (about is None or about(c, slot))
                     and tracker.allows(c.code, slot["start"], slot["end"])[0]), None)
        if pick is not None:
            taken.add(pick.code)
            tracker.add(pick.code, slot["start"], slot["end"])
        chosen.append(pick)
    return chosen


def coalesce_slots(slots: list[dict], available: int, max_still: float) -> list[dict]:
    """When the beat has fewer approved items than slots, neighbouring slots are joined so each item is
    held a little longer instead of the tail of the beat going bare; no joined slot passes max_still."""
    if available <= 0 or len(slots) <= available:
        return slots
    total = slots[-1]["end"] - slots[0]["start"]
    groups = max(available, math.ceil(total / max_still))
    if groups >= len(slots):
        return slots
    per = total / groups
    out: list[dict] = []
    for slot in slots:
        if out and (out[-1]["end"] - out[-1]["start"]) < per - 1e-6 and (
                slot["end"] - out[-1]["start"]) <= max_still:
            out[-1] = {**out[-1], "to": slot["to"], "end": slot["end"]}
        else:
            out.append(dict(slot))
    return out


def validate_assignment(raw: list[dict], slots: list[dict], pool: list[Item]) -> dict[int, Item] | None:
    """The valid part of the agent's choice: a slot that breaks a rule (unknown item, an item already used in the beat, a clip too
    short for its slot) stays empty for the baseline to fill, and every other slot keeps the agent's choice. None only when the
    answer is not a list of assignments at all. Nulls are allowed: a slot may honestly stay empty."""
    if not isinstance(raw, list):
        return None
    by_code = {i.code: i for i in pool}
    used: set[str] = set()
    out: dict[int, Item] = {}
    for a in raw:
        if not isinstance(a, dict) or not isinstance(a.get("slot"), int) or not 0 <= a["slot"] < len(slots):
            continue
        if a.get("asset") is None or a["slot"] in out:
            continue
        item = by_code.get(a["asset"])
        seconds = slots[a["slot"]]["end"] - slots[a["slot"]]["start"]
        if item is None or item.code in used or not fits(item, seconds):
            continue
        used.add(item.code)
        out[a["slot"]] = item
    return out


async def model_director(case: Case, beat: dict, slots_view: list[dict], pool_view: list[dict],
                         db: Session | None = None) -> list[dict]:
    payload = {"beat": beat, "slots": slots_view, "pool": pool_view,
               "rules": {"max_still_seconds": ai_config.mvp().shots.max_still_seconds}}
    try:
        with track_run(db, case.id, "Main Visual Planner: direct", input_summary=beat["beat_id"]) as run:
            data, res = await asyncio.wait_for(
                run_agent("mvp.direct", get_generation_provider(), json.dumps(payload, ensure_ascii=False)),
                ai_config.mvp().call_timeout_s)
            stamp_run(run, res, "mvp_scene_director")
    except (GenerationError, TimeoutError) as e:
        log.warning("scene director failed for %s: %s", beat["beat_id"], e)
        return []
    return (data or {}).get("assignments") or []


DATE_SHARE = 0.02


def add_date_overlay(shots: list[dict], extras: dict) -> None:
    """The beat's date, laid over the picture when it is spoken (from the needs plan, never from a model here)."""
    if extras.get("date_text") and len(shots) >= 1:
        shots.insert(1, {"command": "SHOW_DATE", "share": DATE_SHARE, "motion": "NONE", "speed": 1.0,
                         "transition_in": "CROSSFADE",
                         "overlay": {"kind": "date", "text_en": extras["date_text"]},
                         "why": "the beat is anchored to this date"})


def _take_gap(shots: list[dict], window_len: float, minimum: float) -> dict | None:
    """The longest bare stretch of the beat that can hold a card of at least `minimum` seconds."""
    gaps = [s for s in shots if s.get("gap") and s["share"] * window_len >= minimum]
    return max(gaps, key=lambda s: s["share"]) if gaps else None


def map_seconds() -> float:
    """What a first-mention zoom map needs on screen: the camera move and the hold on the place."""
    variant = ai_config.zoom().variants[ai_config.zoom().variant_rules["first"]]
    return variant.seconds + variant.hold_seconds


def card_seconds_by_kind(timeline) -> dict[str, float]:
    """Seconds of the film the toolkit's fixed cards fill, by kind of card."""
    seconds: dict[str, float] = {}
    for cards in timeline.cards_by_beat.values():
        for card in cards:
            seconds[card["tool_id"]] = round(seconds.get(card["tool_id"], 0.0) + card["end"] - card["start"], 1)
    return seconds


def gap_runs(shots: list[dict], window_len: float) -> list[tuple[int, int, float]]:
    """Consecutive bare stretches of a beat: (first index, last index, seconds)."""
    runs, start = [], None
    for i, s in enumerate(shots + [{"gap": False}]):
        if s.get("gap") and start is None:
            start = i
        elif not s.get("gap") and start is not None:
            runs.append((start, i - 1, sum(x["share"] for x in shots[start:i]) * window_len))
            start = None
    return runs


def add_map_cards(shots: list[dict], extras: dict, window_len: float, places: list[str],
                  mapped: set[str], region: str | None) -> None:
    """A map only where the narration names its place (the bare stretch whose words say it), each place once in
    the film, geocoded with the case's region so a common name resolves near the case. The map gets the time its zoom
    needs (the move and the hold on the place) so the viewer sees where it is; a stretch that cannot give it stays bare."""
    wanted = ([extras["map_place"]] if extras.get("map_place") else []) + places
    for place in wanted:
        if not place or fold(place) in mapped:
            continue
        words = content_words(place)
        need = map_seconds()
        run = next((r for r in gap_runs(shots, window_len) if r[2] >= 0.8 * need and words
                    and words <= content_words(" ".join(s.get("said", "") for s in shots[r[0]:r[1] + 1]))), None)
        if run is None:
            continue
        first, last, seconds = run
        said = " ".join(s.get("said", "") for s in shots[first:last + 1]).strip()
        length = min(need, seconds)
        replacement = [{"command": "SHOW_MAP", "map_place": f"{place}, {region}" if region and "," not in place
                        else place, "share": length / window_len, "motion": "NONE", "speed": 1.0,
                        "transition_in": "CROSSFADE", "said": said,
                        "why": "the narration names this place; a map shows where it is"}]
        if seconds - length > 1e-6:
            replacement.append({"command": "BLACK_SCREEN", "share": (seconds - length) / window_len, "motion": "NONE",
                                "speed": 1.0, "transition_in": "CROSSFADE", "gap": True, "said": said,
                                "why": "no approved visual for this moment"})
        shots[first:last + 1] = replacement
        mapped.add(fold(place))


def absorb_gaps(shots: list[dict], window_len: float) -> None:
    """The last resort before black: hold the picture next to a bare stretch longer (never a clip, never
    past max_hold_seconds). What cannot be absorbed stays bare and is reported."""
    limit = ai_config.mvp().shots.max_still_seconds
    for i, shot in enumerate(list(shots)):
        if not shot.get("gap"):
            continue
        for j in (i - 1, i + 1):
            if 0 <= j < len(shots):
                other = shots[j]
                if (other.get("command") == "NEW_IMAGE" and not other.get("gap")
                        and (other["share"] + shot["share"]) * window_len <= limit + 1e-6):
                    other["share"] += shot["share"]
                    shot["share"] = 0.0
                    break
    shots[:] = [s for s in shots if s["share"] > 1e-9]


TAIL_SECONDS = 0.5


def place_moment_clips(out_beats: list[dict], window_of: dict[str, dict], clips: list[Item],
                       tracker: UsageTracker) -> int:
    """Footage cut for a bare moment goes onto that moment: the stretch whose beat and words are the ones the clip
    was cut for. Clips follow each other when the moment is longer than one clip; a tail shorter than half a
    second is the last clip's closing frame (the renderer holds it), a longer rest stays bare for the next
    resort. Returns how many clips were placed."""
    by_moment: dict[tuple[str, str], list[Item]] = {}
    for item in sorted(clips, key=lambda i: json.loads(i.asset.spec_json or "{}").get("moment", {}).get("order", 0)):
        by_moment.setdefault((item.moment["beat"], item.moment["key"]), []).append(item)
    placed = 0
    for beat in out_beats:
        bid = beat["beat_id"]
        window = window_of[bid]
        window_len = window["end"] - window["start"]
        at, shots = window["start"], []
        for shot in beat["shots"]:
            seconds = shot["share"] * window_len
            if shot.get("gap"):
                left, t = seconds, at
                for item in by_moment.get((bid, MC.moment_key(bid, shot.get("said", ""))), []):
                    if left < 1e-3 or tracker.appearances(item.code):
                        continue
                    length = item.clip_seconds or left
                    use = left if (length >= left - 1e-3 or left - length < TAIL_SECONDS) else length
                    if not tracker.allows(item.code, t, t + use)[0]:
                        continue
                    tracker.add(item.code, t, t + use)
                    shots.append({**_shot({"start": t, "end": t + use}, item, window_len, len(shots),
                                          "footage cut for this moment: it shows what is said"),
                                  "said": shot.get("said", ""), "moment_clip": True})
                    t, left, placed = t + use, left - use, placed + 1
                if left > 1e-3:
                    shots.append({**shot, "share": left / window_len})
            else:
                shots.append(shot)
            at += seconds
        beat["shots"] = shots
    return placed


def place_topical(out_beats: list[dict], window_of: dict[str, dict], items: dict[str, list[Item]],
                  matches: dict[str, list[tuple[str, float, str]]], tracker: UsageTracker,
                  blocked: Callable[[str, Item], bool]) -> int:
    """A bare moment shows an approved picture or video that is related to the words (`topical.py` judged it at least
    half related). A picture not yet shown comes before one that returns; a picture that returns follows the film's
    repetition rules (twice at most, five minutes apart), is held no longer than `max_still_seconds`, and a long
    stretch is cut into pieces, each its own picture. Returns how many pictures were placed."""
    by_code = {i.code: i for group in items.values() for i in group}
    limit = ai_config.mvp().shots.max_still_seconds
    placed = 0
    for beat in out_beats:
        bid = beat["beat_id"]
        window = window_of[bid]
        window_len = window["end"] - window["start"]
        original, at, shots = beat["shots"], window["start"], []
        for k, shot in enumerate(original):
            seconds = shot["share"] * window_len
            ranked = matches.get(MC.moment_key(bid, shot.get("said", "")), []) if shot.get("gap") else []
            if not ranked:
                shots.append(shot)
            else:
                beside = {original[j].get("asset_id") for j in (k - 1, k + 1) if 0 <= j < len(original)}
                new, count = _topical_pieces(shot, at, seconds, window_len, limit, ranked, by_code, tracker,
                                             lambda item, b=bid: blocked(b, item), beside)
                shots.extend(new)
                placed += count
            at += seconds
        beat["shots"] = shots
    return placed


def _topical_pieces(shot: dict, start: float, seconds: float, window_len: float, limit: float,
                    ranked: list[tuple[str, float, str]], by_code: dict[str, Item], tracker: UsageTracker,
                    blocked: Callable[[Item], bool], beside: set[str | None]) -> tuple[list[dict], int]:
    """Fill the stretch from its start with related pictures, one after the other: a picture is held for the rest of
    the stretch (never past `limit`), a clip for its own length, so a short clip takes its part and the next related
    picture takes the rest. A rest nobody is related to stays bare."""
    minimum = ai_config.mvp().shots.min_seconds
    out: list[dict] = []
    previous: str | None = None
    count, at, left = 0, start, seconds
    while left > 0.05:
        order = sorted(ranked, key=lambda r: (tracker.appearances(r[0]) > 0, -r[1]))
        pick = None
        for code, score, why in order:
            item = by_code.get(code)
            if item is None or code == previous or blocked(item) or (code in beside and (at == start or left <= limit)):
                continue
            length = item.clip_seconds
            use = min(left, limit if length is None else min(length, limit))
            if left - use < minimum and left <= limit * 1.15 and (length is None or length >= left - 0.5):
                use = left                       # a sliver is not left behind a picture that can hold it
            if (use >= minimum - 1e-6 or use >= left - 1e-6) and tracker.allows(code, at, at + use)[0]:
                pick = (item, score, why, use)
                break
        if pick is None:
            tail = {**shot, "share": left / window_len}
            if out and out[-1].get("gap"):
                out[-1]["share"] += left / window_len
            else:
                out.append(tail)
            break
        item, score, why, use = pick
        again = tracker.appearances(item.code) > 0
        tracker.add(item.code, at, at + use)
        out.append({**_shot({"start": at, "end": at + use}, item, window_len, len(out),
                            f"related to the words ({score:.2f}): {why}"),
                    "topical": True, "score": score, "repeat": again, "said": shot.get("said", "")})
        previous, count, at, left = item.code, count + 1, at + use, left - use
    return out, count


def repeat_for_gaps(out_beats: list[dict], window_of: dict[str, dict], items: dict[str, list[Item]],
                    tracker: UsageTracker, names: dict[str, set[str]],
                    blocked: Callable[[str, Item], bool]) -> None:
    """The last resort, after every picture, map and alternative graphic has been placed: a moment that is still
    bare may show a picture again when the words over it are about that picture, the film's repetition rules allow
    it (shown at most twice, at least `min_repeat_gap_seconds` between the two) and it is held no longer than
    `max_still_seconds`. A long bare stretch is cut into pieces, each its own picture."""
    limit = ai_config.mvp().shots.max_still_seconds
    everything = [i for group in items.values() for i in group]
    for beat in out_beats:
        window = window_of[beat["beat_id"]]
        window_len = window["end"] - window["start"]
        at, shots = window["start"], []
        original = beat["shots"]
        for k, shot in enumerate(original):
            seconds = shot["share"] * window_len
            if shot.get("gap"):
                beside = {original[j].get("asset_id") for j in (k - 1, k + 1) if 0 <= j < len(original)}
                shots.extend(_repeat_pieces(shot, at, seconds, window_len, limit, everything, tracker, names,
                                            lambda item, bid=beat["beat_id"]: blocked(bid, item), beside))
            else:
                shots.append(shot)
            at += seconds
        beat["shots"] = shots


def _repeat_pieces(shot: dict, start: float, seconds: float, window_len: float, limit: float, everything: list[Item],
                   tracker: UsageTracker, names: dict[str, set[str]], blocked: Callable[[Item], bool],
                   beside: set[str | None]) -> list[dict]:
    """The pieces of one bare stretch. The picture next to the stretch, or in the piece before, would only be held
    longer (a continuation, not a repeat), so it is never taken there."""
    pieces = max(1, math.ceil(seconds / limit - 1e-9))
    length = seconds / pieces
    out: list[dict] = []
    previous: str | None = None
    for n in range(pieces):
        a, b = start + n * length, start + (n + 1) * length
        edge = beside if n in (0, pieces - 1) else set()
        pick = next((c for c in sorted(everything, key=lambda i: (tracker.last_shown(i.code) or 0.0, i.rank))
                     if tracker.appearances(c.code) >= 1 and c.code != previous and c.code not in edge and fits(c, length)
                     and not blocked(c)
                     and related(c, shot.get("said", ""), names) and tracker.allows(c.code, a, b)[0]), None)
        previous = pick.code if pick else None
        if pick is None:
            if out and out[-1].get("gap"):
                out[-1]["share"] += length / window_len
            else:
                out.append({**shot, "share": length / window_len})
            continue
        tracker.add(pick.code, a, b)
        out.append({**_shot({"start": a, "end": b}, pick, window_len, n,
                            "the same picture again, the last resort for a moment with nothing else: the words are about it"),
                    "repeat": True, "said": shot.get("said", "")})
    return out


def same_material(codes: list[str], slots: list[dict], pool: list[Item], tracker: UsageTracker) -> dict[int, Item]:
    """The English film's pictures of a beat, in their order, given to this language's slots of the beat. A slot with no
    English picture left stays for the usual fill."""
    by_code = {i.code: i for i in pool}
    chosen: dict[int, Item] = {}
    for n, code in enumerate(codes[:len(slots)]):
        item = by_code.get(code)
        if item is not None:
            tracker.add(item.code, slots[n]["start"], slots[n]["end"])
            chosen[n] = item
    return chosen


def free_slots(window: dict, stretches: list[tuple[float, float]]) -> list[dict]:
    """Picture slots over the stretches of a beat the toolkit left free, cut at sentence ends like a whole beat."""
    slots = []
    for begin, end in stretches:
        inside = [(i, s) for i, s in enumerate(window["sentences"]) if s["end"] > begin + 0.01 and s["start"] < end - 0.01]
        part = {"beat_id": window["beat_id"], "start": begin, "end": end, "sentences": [s for _, s in inside]}
        offset = inside[0][0] if inside else 0
        slots += [{**slot, "from": slot["from"] + offset, "to": slot["to"] + offset} for slot in make_slots(part)]
    return slots


def card_shot(card: dict, window_len: float, region: str | None = None) -> dict:
    """A card or a map the toolkit fixed, as the shot the planner stores: it keeps its own time and is never moved."""
    share = (card["end"] - card["start"]) / window_len
    if card["kind"] == "map":
        place = card["place"]
        return {"command": "SHOW_MAP", "map_place": f"{place}, {region}" if region and "," not in place else place,
                "share": share, "motion": "NONE", "speed": 1.0, "transition_in": "CROSSFADE", "said": "",
                "why": card["why"], "detective_action_key": card["action_key"], "fixed": True}
    shot = {"command": "SHOW_GRAPHIC", "share": share, "motion": "NONE", "speed": 1.0, "transition_in": "FADE_BLACK",
            "why": card["why"], "graphic": card["graphic"], "detective_action_key": card["action_key"], "fixed": True}
    for key in ("reuse_reason", "compressed", "competing_speech"):
        if card.get(key):
            shot[key] = card[key]
    return shot


def with_cards(picture_shots: list[dict], slots: list[dict], cards: list[dict], window_len: float,
               region: str | None = None) -> list[dict]:
    """The beat's shots in time order: the pictures of the free slots and the fixed cards and maps."""
    placed = [(slot["start"], shot) for slot, shot in zip(slots, picture_shots, strict=True)]
    placed += [(card["start"], card_shot(card, window_len, region)) for card in cards]
    return [shot for _, shot in sorted(placed, key=lambda item: item[0])]


def _shot(slot: dict, item: Item | None, window_len: float, index: int, why: str, said: str = "") -> dict:
    share = (slot["end"] - slot["start"]) / window_len
    if item is None:
        return {"command": "BLACK_SCREEN", "share": share, "motion": "NONE", "speed": 1.0,
                "transition_in": "CROSSFADE", "gap": True, "said": said,
                "why": "no approved visual for this moment"}
    video = item.asset.asset_type == "video"
    return {"command": "SHOW_CLIP" if video else "NEW_IMAGE", "share": share, "asset_id": item.code,
            "motion": "NONE" if video else PHOTO_MOTIONS[index % len(PHOTO_MOTIONS)], "speed": 1.0,
            "transition_in": "CROSSFADE", "role": item.role, "why": why}


def bare_stretches(out_beats: list[dict], window_of: dict[str, dict]) -> list[dict]:
    """Every moment of the film that still has nothing to show, with the words spoken over it."""
    gaps = []
    for beat in out_beats:
        window = window_of[beat["beat_id"]]
        window_len = window["end"] - window["start"]
        at = window["start"]
        for shot in beat["shots"]:
            seconds = shot["share"] * window_len
            if shot.get("gap"):
                gaps.append({"beat": beat["beat_id"], "start": round(at, 2), "end": round(at + seconds, 2),
                             "said": (shot.get("said") or "")[:240]})
            at += seconds
    return gaps


REVIEWS_BEFORE_FALLBACK = 1


def reviews_done(plan: VisualPlan) -> int:
    """How many times the run has stopped for the owner's picture review and been resumed."""
    return int(json.loads(plan.validation_json or "{}").get("mvp", {}).get("reviews") or 0)


def cover_approved(plan: VisualPlan) -> bool:
    """The fallback for moments that stay bare (a picture shown again, then the neighbours' cover) may run: after the
    owner's review (the case search, the review, then the general search and the cover), or by saying so, unless the
    owner withdrew it."""
    mvp = json.loads(plan.validation_json or "{}").get("mvp", {})
    approved = (mvp.get("neighbour_cover") or {}).get("approved")
    return approved is True or (reviews_done(plan) >= REVIEWS_BEFORE_FALLBACK and approved is not False)


async def direct_film(db: Session, case: Case, plan: VisualPlan, manifest: dict,
                      graph_id: int | None, beat_order: dict[str, int], beats: dict[str, dict],
                      director: Director | None = None, target: VisualPlan | None = None,
                      entities: list[dict] | None = None, region: str | None = None,
                      topical: dict[str, list[tuple[str, float, str]]] | None = None,
                      cover_last: bool = True, timeline=None, sequence=None, person_hints: list[dict] | None = None) -> dict:
    """Plan the film around the toolkit's fixed cards: the free stretches of every beat get approved pictures and
    clips. Pictures are not asked for again: the director's choices are cached per beat. The fallback (a picture
    shown again, then the neighbouring pictures) fills what is still bare, but only when `cover_last` says every other
    source (the web search, topical pictures) has been tried and the owner has reviewed twice."""
    return await _direct_pass(db, case, plan, manifest, graph_id, beat_order, beats, director, target or plan, entities,
                              region, topical, cover=cover_last and cover_approved(plan), cover_last=cover_last,
                              timeline=timeline, sequence=sequence, person_hints=person_hints)


async def _direct_pass(db: Session, case: Case, plan: VisualPlan, manifest: dict,
                       graph_id: int | None, beat_order: dict[str, int], beats: dict[str, dict],
                       director: Director | None, target: VisualPlan, entities: list[dict] | None,
                       region: str | None, topical: dict[str, list[tuple[str, float, str]]] | None,
                       force: bool = False, cover: bool = False, cover_last: bool = True, timeline=None,
                       sequence=None, person_hints: list[dict] | None = None) -> dict:
    """One planning round: beat by beat, agent first, rules always. `plan` holds the approved requirements; the shot
    list is stored on `target` (the language's own plan row). `cover` lets the moments that stay bare be covered from
    their neighbours (after the owner's second review)."""
    entities = entities or json.loads(plan.requirements_json or "{}").get("entities") or []
    names = {e["key"]: content_words(" ".join([e["name"], *e.get("aliases", [])])) for e in entities}
    place_names = {e["key"]: e["name"] for e in entities if e.get("type") in ("place", "building")}
    mapped: set[str] = set()
    cfg = ai_config.mvp().shots
    language = json.loads(target.validation_json or "{}").get("mvp", {}).get("language")
    forms = NS.load(db, case.id, language) if language else None       # how this language's narration writes the names
    gate = PersonGate.for_film(db, case, manifest["timeline"].get("sentences") or [], entities, forms)      # no photo or clip of a person before the film names them
    starts = {w["beat_id"]: w["start"] for w in beat_windows(manifest)}

    def blocked(bid: str, asset: VisualAsset) -> bool:
        """The story has not told what the picture shows at this beat, or a person it shows is first named only later in this beat or after it."""
        return reveal_blocked(db, graph_id, beat_order, bid, asset) or gate.blocks_at(asset, starts.get(bid, 0.0))

    items = approved_items(db, plan)
    tracker = UsageTracker({i.code: asset_facts(i.asset) for group in items.values() for i in group})
    moment_clips = [i for group in items.values() for i in group if i.moment and i.moment.get("language") == language]
    items = {b: [i for i in group if not i.moment] for b, group in items.items()}
    out_beats, candidates, window_of, agent_used = [], {}, {}, 0
    every_item = {i.code: i for group in items.values() for i in group}
    windows = beat_windows(manifest)
    if timeline is None:           # no toolkit film: every beat is free for pictures
        from app.documentary.detective.timeline import film_timeline

        timeline = film_timeline(windows, [], language)
    extras = {b["beat_id"]: b for b in json.loads(plan.requirements_json or "{}").get("beats") or []}
    crime_cfg = ai_config.zoom().crime_maps
    scenes = await CS.ensure(db, case) if crime_cfg.enabled else []       # the same crime scenes for every language
    fingerprint = hashlib.sha256(json.dumps({
        "crime_scenes": [[s.place, s.mention_share] for s in scenes], "crime_maps": crime_cfg.model_dump(),
        "windows": [[w["beat_id"], round(w["start"], 2), round(w["end"], 2), len(w["sentences"]), card_tail(w)]
                    for w in windows],
        "items": {b: [[i.code, i.role, i.asset.sha256, i.asset.owner_note] for i in group] for b, group in items.items()},
        "graph": graph_id, "shots": cfg.model_dump(),
        "extras": {b: [e.get("date_text"), (e.get("quote") or {}).get("text")] for b, e in extras.items()},
        "places": sorted(place_names), "region": region,
        "requirements": {b: sorted(r["key"] for r in rs) for b, rs in sorted(counted_requirements(db, plan).items())},
        "repeat": ai_config.visual_direction.model_dump(), "neighbour_cover": cover_approved(plan), "cover_last": cover_last,
        "timeline": {b: [[c["action_key"], c["start"], c["end"]] for c in cs]
                     for b, cs in sorted(timeline.cards_by_beat.items())},
        "sequence": sorted((sequence or {}).items()), "person_gate": sorted((k, round(v, 1) if v != float("inf") else -1) for k, v in gate.earned.items()),
        "hints": sorted([h["asset"], h["entity_key"], h["rank"]] for h in person_hints or []),
        "moment_clips": sorted([i.code, i.moment["beat"], i.moment["key"]] for i in moment_clips),
        "topical": {k: [[c, s_] for c, s_, _w in rows] for k, rows in sorted((topical or {}).items())}}, sort_keys=True).encode()).hexdigest()
    previous = json.loads(target.validation_json or "{}").get("plan") or {}
    if not force and target.status == "planned" and previous.get("fingerprint") == fingerprint:
        return previous
    beat_cache: dict = previous.get("beat_cache") or {}
    new_cache: dict = {}
    for window in windows:
        bid = window["beat_id"]
        cards = timeline.cards_by_beat.get(bid, [])
        slots = free_slots(window, timeline.free_by_beat[bid])
        if not slots and cards:       # the toolkit's cards fill the whole beat: nothing for the planner to fill
            window_len = window["end"] - window["start"]
            out_beats.append({"beat_id": bid, "shots": with_cards([], [], cards, window_len, region)})
            window_of[bid], candidates[bid] = window, []
            continue
        if not slots:
            continue
        pool = [i for i in items.get(bid, []) if not blocked(bid, i.asset)]
        beat_text = " ".join(x["speech"] for x in window["sentences"])
        named = [i for i in named_in_text(items, pool, beat_text, forms) if not blocked(bid, i.asset)]
        named_codes = {i.code for i in named}
        pool += named
        first_here = first_mentions_in(person_hints or [], window)         # the inspector's photos for the persons named here first
        hinted = [i for code, i in every_item.items() if code in first_here and code not in {p.code for p in pool}
                  and not blocked(bid, i.asset)]
        pool += hinted
        named_codes |= {i.code for i in hinted}
        near = [i for other, group in items.items() if abs(beat_order.get(other, 99) - beat_order.get(bid, 0)) <= 2
                and other != bid for i in group
                if i.entity in {p.entity for p in pool} and not blocked(bid, i.asset)]
        slots = coalesce_slots(slots, len(pool) + len(near), cfg.max_still_seconds)
        chosen: dict[int, Item] = {}
        pool_key = hashlib.sha256(json.dumps(
            [[i.code, i.role, tracker.appearances(i.code), i.asset.owner_note] for i in pool] + [[s_["start"], s_["end"]] for s_ in slots],
            sort_keys=True).encode()).hexdigest()
        cached = beat_cache.get(bid)
        if sequence is not None and bid in sequence:      # the same pictures in the same order, re-timed to this language
            chosen = same_material(sequence[bid], slots, items.get(bid, []) + near, tracker)
        elif cached and cached["key"] == pool_key:
            by_code = {i.code: i for i in pool}
            chosen = {int(n): by_code[c] for n, c in cached["assignment"].items() if c in by_code}
            for n, item in chosen.items():
                tracker.add(item.code, slots[n]["start"], slots[n]["end"])
        elif director is not None and pool:
            slots_view = [{"slot": n, "seconds": round(s["end"] - s["start"], 1),
                           "sentences": [x["speech"] for x in window["sentences"][s["from"]:s["to"] + 1]]}
                          for n, s in enumerate(slots)]
            per_call = cfg.director_slots_per_call
            for first in range(0, len(slots), per_call):       # one scene at a time: the names are read in context
                numbers = list(range(first, min(first + per_call, len(slots))))
                left = [i for i in pool if i.code not in {c.code for c in chosen.values()}]
                if not left:
                    break
                pool_view = [{"asset": i.code, "kind": i.asset.asset_type, "role": i.role, "entity": i.entity,
                              "who": readable(i.entity), "depicts": DS.depicts(i.asset),
                              "people_shown": [readable(e) for e in i.people], "owner_note": i.asset.owner_note,
                              "clip_seconds": i.clip_seconds, "shown_before": tracker.appearances(i.code), "serves": i.serves,
                              "named_in_text": i.code in named_codes, "first_mention_of": first_here.get(i.code)} for i in left]
                scene = [{**slots_view[n], "slot": k} for k, n in enumerate(numbers)]
                proposal = validate_assignment(await director(case, beats.get(bid, {"beat_id": bid}), scene, pool_view),
                                               [slots[n] for n in numbers], left)
                for k, item in sorted((proposal or {}).items()):
                    n = numbers[k]
                    if tracker.appearances(item.code) == 0 and tracker.allows(item.code, slots[n]["start"], slots[n]["end"])[0]:
                        tracker.add(item.code, slots[n]["start"], slots[n]["end"])
                        chosen[n] = item
            agent_used += 1 if chosen else 0
        if not (cached and cached["key"] == pool_key):
            new_cache[bid] = {"key": pool_key, "assignment": {str(n): i.code for n, i in chosen.items()}}
        else:
            new_cache[bid] = cached
        leftover = [n for n in range(len(slots)) if n not in chosen]
        taken = {i.code for i in chosen.values()}
        slot_text = {id(sl): " ".join(x["speech"] for x in window["sentences"][sl["from"]:sl["to"] + 1])
                     for sl in slots}
        fill = baseline_assign([slots[n] for n in leftover],
                               requirement_first([i for i in pool if i.code not in taken]), tracker,
                               [i for i in near if i.code not in taken],
                               lambda item, sl: related(item, slot_text.get(id(sl), ""), names))
        for n, item in zip(leftover, fill, strict=True):
            if item is not None:
                chosen[n] = item
        window_len = window["end"] - window["start"]
        shots = [_shot(s, chosen.get(n), window_len, n, "approved item for this moment",
                       slot_text.get(id(s), "")) for n, s in enumerate(slots)]
        spoken = " ".join(x["speech"] for x in window["sentences"])
        places = [name for key, name in place_names.items() if content_words(name) <= content_words(spoken)]
        shots = with_cards(shots, slots, cards, window_len, region)
        mapped.update(fold(c["place"]) for c in cards if c["kind"] == "map")
        add_map_cards(shots, extras.get(bid) or {}, window_len, places, mapped, region)
        add_date_overlay(shots, extras.get(bid) or {})
        absorb_gaps(shots, window_len)
        total = sum(s["share"] for s in shots)
        for s in shots:
            s["share"] = round(s["share"] / total, 5)
        out_beats.append({"beat_id": bid, "shots": shots})
        window_of[bid] = window
        candidates[bid] = sorted({i.code for i in pool + near})
    crime = CM.enforce(out_beats, window_of, scenes, region, map_seconds(), gap_runs, crime_cfg) if crime_cfg.enabled else None
    cut_in = place_moment_clips(out_beats, window_of, moment_clips, tracker)
    topical_in = place_topical(out_beats, window_of, items, topical or {}, tracker,
                               lambda bid, item: blocked(bid, item.asset))
    if cover_approved(plan):          # a picture is shown again only as the fallback, after the owner's second review
        repeat_for_gaps(out_beats, window_of, items, tracker, names,
                        lambda bid, item: blocked(bid, item.asset))
    covered = NC.NeighbourCover(out_beats, window_of, items, tracker, names, beat_order,
                                lambda bid, item: blocked(bid, item.asset),
                                related, _shot).run() \
        if cover else []
    satisfied = SA.RequirementPass(out_beats, window_of, items, counted_requirements(db, plan), tracker,
                                   lambda bid, item: blocked(bid, item.asset),
                                   fits, _shot).run()
    swept = sweep_gaps(out_beats, window_of, {i.code: i.asset for group in items.values() for i in group} | {i.code: i.asset for i in moment_clips}, gate)    # whatever path placed it
    gaps = bare_stretches(out_beats, window_of)
    report = {"person_gate": swept, "fingerprint": fingerprint, "beat_cache": new_cache, "beats": len(out_beats), "shots": sum(len(b["shots"]) for b in out_beats),
              "gaps": gaps, "crime_maps": crime, "neighbour_cover": covered, "requirements_placed": satisfied, "gap_seconds": round(sum(g["end"] - g["start"] for g in gaps), 1),
              "agent_directed_beats": agent_used, "moment_clips_placed": cut_in, "topical_placed": topical_in, "alternatives": card_seconds_by_kind(timeline), "assets_used": len({c for c in tracker.facts if tracker.appearances(c)}),
              "reuse": {c: tracker.appearances(c) for c in tracker.facts if tracker.appearances(c) > 1}}
    target.plan_json = json.dumps({"beats": out_beats, "candidates": candidates, "mvp": True},
                                  ensure_ascii=False)
    target.status = "planned"
    validation = json.loads(target.validation_json or "{}")
    target.validation_json = json.dumps({**validation, "plan": {"status": "valid" if not gaps else "needs_review",
                                                               **report}}, ensure_ascii=False)
    db.commit()
    return report
