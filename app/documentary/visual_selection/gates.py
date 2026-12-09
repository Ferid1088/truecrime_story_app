"""Hard gates of the picture side, for every case and language.

1. The person gate (Poirot rule): a photo, clip, portrait or board card that shows or names a person the story keeps back (the victim from act 2, the culprits
   from act 6: the story plan's `withheld_names`, else the people the case's facts call accused) may not be on screen before the film itself names that person.
   The moment is the first sentence of the film's own narration that names them (the same moment the drawing portraits use).
2. The video gate: a video or a clip of one is used only when it is provably about the case (its source names a person or a specific place of the case) and, when it
   shows people, when who they are is tied to the case. Unknown or unrelated is not allowed.
3. The seen-items gate: only pictures the owner saw may be in a film. The owner's approval records the pictures that were approved; what was added later waits for his
   approval and is left out meanwhile. Pictures the app itself makes (generated reconstructions, maps, cards) and the owner's own uploads are exempt."""

from __future__ import annotations

import json
import re
from datetime import datetime

from sqlalchemy.orm import Session

from app.db.models import (
    Case,
    Fact,
    MvpCandidate,
    MvpRequirement,
    StoryPlan,
    VisualAsset,
    VisualPlan,
)
from app.documentary.mvp import describe as DS
from app.documentary.production import picture_rules as PR
from app.documentary.visual_selection.settings import settings
from app.language_pipeline.glossary import fold

NEVER = float("inf")


def _norm(text: str) -> str:
    return fold(text or "")


# --- the person gate ---------------------------------------------------------------------------------------------------------------------------------------

def _matches(entity: dict, name: str) -> bool:
    wanted = _norm(name)
    names = [_norm(entity.get("name") or ""), *[_norm(a) for a in entity.get("aliases") or []], _norm(entity["key"].replace("_", " "))]
    return bool(wanted) and any(n and (wanted == n or wanted in n or n in wanted) for n in names)


def gated_persons(db: Session, case: Case, entities: list[dict]) -> dict[str, str]:
    """{entity key: role} of the people the story keeps back. The story plan's withheld names first; for a plan without them, the people the case's facts call accused."""
    cfg = settings()["person_gate"]
    people = [e for e in entities if e.get("type") == "person"]
    plan = (db.query(StoryPlan).filter(StoryPlan.case_id == case.id, StoryPlan.status == cfg["story_plan_status"]).order_by(StoryPlan.id.desc()).first())
    out: dict[str, str] = {}
    for entry in (json.loads(plan.plan_json or "{}").get("withheld_names") or []) if plan else []:
        if isinstance(entry, dict) and entry.get("role") in cfg["gated_roles"]:
            for e in people:
                if _matches(e, str(entry.get("name") or "")):
                    out[e["key"]] = entry["role"]
    if out:
        return out
    terms = tuple(cfg["accused_terms"])
    claims = [(f.claim or "").lower() for f in db.query(Fact).filter(Fact.case_id == case.id).all()]
    for e in people:
        last = _norm(e["name"]).split()[-1] if e.get("name") else ""
        if last and any(last in c and any(t in c for t in terms) for c in map(_norm, claims)):
            out[e["key"]] = "culprit"
    return out


class PersonGate:
    """Who may be shown when: `earned` is the first moment the film may show each gated person (the first sentence that names them, never when it never does)."""

    def __init__(self, earned: dict[str, float] | None = None, entities: list[dict] | None = None, forms: PR.NameForms | None = None):
        self.earned = dict(earned or {})
        self.entities = {e["key"]: e for e in entities or []}
        self.forms = forms

    @classmethod
    def for_film(cls, db: Session, case: Case, sentences: list[dict], entities: list[dict], forms: PR.NameForms | None = None) -> PersonGate:
        gated = gated_persons(db, case, entities)
        named = forms.named_by if forms else PR.named_by
        earned = {}
        for key in gated:
            hit = next((s for s in sorted(sentences, key=lambda s: s["start"]) if named(s.get("display") or s.get("speech") or "", key)), None)
            earned[key] = hit["start"] if hit else NEVER
        return cls(earned, entities, forms)

    def _text_names(self, text: str, key: str) -> bool:
        cfg = settings()["person_gate"]
        full, last = PR.names_of(key)
        low = _norm(text)
        if full and full in low:
            return True
        if last and len(last) >= cfg["min_last_name_chars"] and re.search(rf"\b{re.escape(last)}", low):
            return True
        return bool(self.forms and self.forms.mentions(text, key, True))

    def persons_in(self, asset: VisualAsset) -> set[str]:
        """The gated people a picture shows or names: the people its card says it shows, the entities it was found for, and the people its caption names."""
        if not self.earned or asset is None:
            return set()
        found = {k for k in DS.people_of(asset) if k in self.earned}          # whom the picture's card says it shows
        if (asset.subject_type or "") == "person" or asset.asset_type == "video":          # a portrait or a clip: the entities it was found for and the names in its caption
            found |= {k for k in json.loads(asset.entities_json or "[]") if k in self.earned}
            if getattr(asset, "entity_key", None) in self.earned:
                found.add(asset.entity_key)
            text = " ".join(filter(None, [asset.title, asset.description, asset.caption, (json.loads(asset.spec_json or "{}").get("picture_card") or {}).get("shows")]))
            found |= {k for k in self.earned if self._text_names(text, k)}
        return found

    def reason_at(self, asset: VisualAsset, t: float) -> str | None:
        late = sorted(k for k in self.persons_in(asset) if self.earned[k] > t + 1e-6)
        if not late:
            return None
        k = late[0]
        when = "never named in this film" if self.earned[k] == NEVER else f"first named at {self.earned[k]:.0f} s"
        return f"shows or names {k} before the film names them ({when})"

    def blocks_at(self, asset: VisualAsset | None, t: float) -> bool:
        return asset is not None and self.reason_at(asset, t) is not None

    def title_names(self, text: str, t: float) -> list[str]:
        """The gated people a text (a board card's title) names before the film does."""
        return [k for k, when in self.earned.items() if when > t + 1e-6 and self._text_names(text, k)]


def sweep_shots(shots: list[dict], assets: dict[str, VisualAsset], gate: PersonGate | None) -> list[dict]:
    """Turn every picture or clip shot that breaks the person gate into a bare moment (the planner's gap rules then cover it with something allowed). Returns what was removed."""
    if gate is None or not gate.earned:
        return []
    removed = []
    for n, shot in enumerate(shots):
        asset = assets.get(shot.get("asset_id") or "")
        if shot.get("kind") in ("image", "video") and asset is not None and (why := gate.reason_at(asset, shot["start"])):
            removed.append({"asset": asset.asset_code, "start": round(shot["start"], 2), "why": why})
            shots[n] = PR.bare(shot["start"], shot["end"], shot.get("beat_id"))
    return removed


def sweep_gaps(out_beats: list[dict], window_of: dict[str, dict], assets: dict[str, VisualAsset], gate: PersonGate | None) -> list[dict]:
    """The planner's own shot lists: every shot of a picture or clip that shows or names a person before the film names them becomes a bare stretch (a gap the fill and the
    fallbacks then cover with something allowed). Returns what was removed, for the plan's report."""
    if gate is None or not gate.earned:
        return []
    removed = []
    for beat in out_beats:
        window = window_of[beat["beat_id"]]
        length, at = window["end"] - window["start"], window["start"]
        for n, shot in enumerate(beat["shots"]):
            seconds = shot["share"] * length
            asset = assets.get(shot.get("asset_id") or "")
            if asset is not None and not shot.get("gap") and (why := gate.reason_at(asset, at)):
                removed.append({"beat": beat["beat_id"], "asset": asset.asset_code, "start": round(at, 2), "why": why})
                beat["shots"][n] = {"command": "BLACK_SCREEN", "share": shot["share"], "motion": "NONE", "speed": 1.0, "transition_in": "CROSSFADE", "gap": True,
                                    "said": shot.get("said") or "", "why": "no approved visual for this moment"}
            at += seconds
    return removed


def person_gate_problems(shots: list[dict], assets: dict[str, VisualAsset], gate: PersonGate | None) -> list[str]:
    """What still breaks the gate in a finished timeline: a photo or clip of a person before they are named, a board card whose title names them early."""
    if gate is None or not gate.earned:
        return []
    found = []
    for shot in shots:
        asset = assets.get(shot.get("asset_id") or "")
        if shot.get("kind") in ("image", "video") and asset is not None and (why := gate.reason_at(asset, shot["start"])):
            found.append(f"{asset.asset_code} at {shot['start']:.1f}s {why}")
        if shot.get("kind") == "detective_board":
            for card in (shot.get("card") or {}).get("cards") or []:
                title = card.get("title") if isinstance(card.get("title"), str) else " ".join(map(str, (card.get("title") or {}).values()))
                early = gate.title_names(title or "", shot["start"])
                if early:
                    found.append(f"a board card at {shot['start']:.1f}s names {', '.join(early)} before the film does")
    return found


# --- the video gate ----------------------------------------------------------------------------------------------------------------------------------------

def _source_of(db: Session, asset: VisualAsset) -> VisualAsset:
    parent = (json.loads(asset.spec_json or "{}")).get("parent")
    if not parent:
        return asset
    return db.query(VisualAsset).filter(VisualAsset.case_id == asset.case_id, VisualAsset.asset_code == parent).first() or asset


def source_text(db: Session, asset: VisualAsset) -> str:
    """What the video's own source says about it: title, description and name of the page or channel of the video the clip was cut from."""
    src = _source_of(db, asset)
    return " ".join(filter(None, [src.title, src.description, src.caption, src.source_name, src.page_url]))


def _names_in(text: str, entities: list[dict], kinds: tuple[str, ...]) -> list[str]:
    cfg = settings()["video_gate"]
    low, out = _norm(text), []
    for e in entities:
        if e.get("type") not in kinds or not e.get("name"):
            continue
        full = _norm(e["name"])
        last = full.split()[-1] if full.split() else ""
        if full and full in low or (e["type"] == "person" and len(last) >= cfg["proof_min_name_chars"] and re.search(rf"\b{re.escape(last)}\b", low)):
            out.append(e["key"])
    return out


def video_verdict(db: Session, asset: VisualAsset, entities: list[dict]) -> tuple[bool, str]:
    """(allowed, why) for a video or a clip. Provably about the case, and when it shows people, tied to the case by name or by a recorded identity check."""
    cfg = settings()["video_gate"]
    spec = json.loads(asset.spec_json or "{}")
    src_spec = json.loads(_source_of(db, asset).spec_json or "{}")
    if spec.get(cfg["owner_flag"]) or src_spec.get(cfg["owner_flag"]):
        return True, "the owner confirmed the video is about the case"
    text = source_text(db, asset)
    named_people = _names_in(text, entities, ("person",))
    named_places = _names_in(text, entities, ("place", "building"))
    if not named_people and not named_places:
        return False, cfg["reject_reason"]
    depicted = " ".join(filter(None, [DS.depicts(asset), asset.title, asset.description])).lower()
    shows_people = any(re.search(rf"\b{t}\b", depicted) for t in cfg["person_terms"])
    if shows_people and not named_people and not (spec.get(cfg["identity_flag"]) or src_spec.get(cfg["identity_flag"])):
        return False, "the video shows people and nothing ties them to the case: its source names a place only, no person, and no identity check is recorded"
    return True, "its source names " + ", ".join(named_people + named_places)


# --- the seen-items gate -----------------------------------------------------------------------------------------------------------------------------------

def approved_asset_ids(db: Session, plan: VisualPlan) -> set[int]:
    return {a for (a,) in db.query(MvpCandidate.visual_asset_id).join(MvpRequirement, MvpRequirement.id == MvpCandidate.requirement_id)
            .filter(MvpRequirement.visual_plan_id == plan.id, MvpCandidate.final_status == "approved")}


def unseen_asset_ids(db: Session, plan: VisualPlan, record: dict | None) -> set[int]:
    """The approved pictures the owner has not seen: not in the approval's recorded list (an approval recorded before the list existed counts the pictures that
    existed when it was given). None when nothing is approved yet (then nothing is hidden: the owner has not decided)."""
    if record is None:
        return set()
    ids = approved_asset_ids(db, plan)
    exempt = settings()["seen_items"]["exempt_providers"]
    if record.get("asset_ids") is not None:
        seen = set(record["asset_ids"])
    else:
        given = datetime.fromisoformat(record["approved_at"])
        seen = {a.id for a in db.query(VisualAsset).filter(VisualAsset.id.in_(ids or [0])).all() if a.created_at is not None and a.created_at <= given}
    return {a.id for a in db.query(VisualAsset).filter(VisualAsset.id.in_(ids - seen or [0])).all() if a.provider not in exempt}


def unapproved_shots(shots: list[dict], assets: dict[str, VisualAsset], allowed_codes: set[str]) -> list[str]:
    """Shots whose picture, clip or document the owner never approved: not in the approved package of the film's plan and not made by the app (maps, cards, labelled
    reconstructions) or uploaded by the owner. A film with any of these is not rendered."""
    exempt = settings()["seen_items"]["exempt_providers"]
    out = []
    for shot in shots:
        code = shot.get("asset_id")
        if not code or shot.get("kind") not in ("image", "video", "document") or code in allowed_codes:
            continue
        asset = assets.get(code)
        if asset is not None and asset.provider in exempt:
            continue
        out.append(f"{code} at {shot['start']:.1f}s ({asset.provider if asset else 'unknown'}, {asset.title[:50] if asset and asset.title else ''})")
    return out


def reject_unrelated_videos(db: Session, case_id: int, entities: list[dict]) -> list[dict]:
    """Take back every approval, hold or pending verdict of a video or clip that is not provably about the case (what an older run let in): the candidates become rejected with the reason,
    for every plan of the case. Returns one row per video asset: what it was and why it was refused."""
    rows = (db.query(MvpCandidate, VisualAsset).join(VisualAsset, VisualAsset.id == MvpCandidate.visual_asset_id).join(MvpRequirement, MvpRequirement.id == MvpCandidate.requirement_id)
            .filter(MvpRequirement.case_id == case_id, VisualAsset.asset_type == "video", VisualAsset.provider != "generated",
                    MvpCandidate.final_status.in_(("approved", "needs_review", "pending", "transient_failure"))).all())
    refused: dict[int, dict] = {}
    for cand, asset in rows:
        allowed, why = video_verdict(db, asset, entities)
        if allowed:
            continue
        entry = refused.setdefault(asset.id, {"asset": asset.asset_code, "title": asset.title, "source": _source_of(db, asset).page_url or _source_of(db, asset).source_url,
                                              "source_title": _source_of(db, asset).title, "was": set(), "why": why})
        entry["was"].add(cand.final_status)
        cand.final_status, cand.identity_status = "rejected", "rejected"
        cand.reasons_json = json.dumps([why])
    db.commit()
    return [{**e, "was": sorted(e["was"])} for e in refused.values()]
