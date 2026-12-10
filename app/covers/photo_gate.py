"""The owner's "I'm finished" with the photographs of a case's covers. Finishing records which photographs of the victim are approved at that moment and then makes every cover of the case with them,
in turn when there are fewer approved photographs than covers (no paid call: the covers are composed in code, new proposed versions only, nothing approved is touched). A case whose covers
need a photograph cannot be finished with none approved."""

from __future__ import annotations

import json
import logging
import re

from sqlalchemy.orm import Session

from app.core.ai_config import ai_config
from app.covers import compose as C
from app.covers import face_rule as FR
from app.covers import proposals as P
from app.covers import variants as V
from app.db.models import Case, CoverPhotoApproval, VisualAsset
from app.documentary.speaker_labels import entries_of

log = logging.getLogger(__name__)
KEYS = ("long", *ai_config.creative_pack.clip_keys)           # the film's cover and the Shorts'


class PhotoGateError(Exception):
    pass


def _assignment_of(row: CoverPhotoApproval | None) -> dict[str, int]:
    """{cover key: photograph id} the owner chose (an older record that only listed photographs gives them to the covers in turn)."""
    if row is None:
        return {}
    kept = json.loads(row.photo_ids_json or "{}")
    if isinstance(kept, dict) and "assignment" in kept:
        return dict(kept["assignment"])
    return {key: kept[i % len(kept)] for i, key in enumerate(KEYS)} if isinstance(kept, list) and kept else dict(kept) if isinstance(kept, dict) else {}


def _override_of(row: CoverPhotoApproval | None) -> list[int]:
    """The photographs the owner chose although they do not meet the face rule (his own decision)."""
    kept = json.loads(row.photo_ids_json or "{}") if row else {}
    return list(kept.get("override") or []) if isinstance(kept, dict) else []


def status(db: Session, case_id: int) -> dict:
    row = db.query(CoverPhotoApproval).filter_by(case_id=case_id).first()
    assignment = _assignment_of(row)
    return {"finished": row is not None, "approved_by": row.approved_by if row else None, "assignment": assignment, "override": _override_of(row), "photo_ids": sorted(set(assignment.values())),
            "finished_at": row.finished_at.isoformat() if row else None}


def _slug(name: str) -> str:
    return re.sub(r"\W+", "_", name.lower()).strip("_")


def _victim_first(db: Session, case: Case, people: list[dict]) -> list[dict]:
    """The people of the cover review with the case's VICTIM first and alone as the covers' subject: the person whose name is the victim role's name (a photograph the owner flagged for the covers does not
    make another entity the subject). A photograph flagged for the covers under another person's entity (a mislabelled entity such as a lawyer's name) is not one of the victim's. Empty when the case names
    no victim among the people that have photographs."""
    victim = next((set(re.findall(r"\w+", e["name"].lower())) for e in entries_of(db, case) if e["role"] == "victim"), None)
    person = next((p for p in people if victim and victim <= set(re.findall(r"\w+", p["name"].lower()))), None)
    if person is None:
        return []
    own = _slug(person["entity_key"])
    foreign = {p["asset_id"] for p in person["photos"] if (asset := db.get(VisualAsset, p["asset_id"])) is not None and asset.cover_photo and asset.entity_key and _slug(asset.entity_key) != own}
    return [{**person, "photos": [p for p in person["photos"] if p["asset_id"] not in foreign]}, *(q for q in people if q is not person)]


def approved_photos(db: Session, case: Case, language: str) -> tuple[str | None, list[int]]:
    """(the entity key of the person the covers show, the ids of that person's approved photographs): the case's victim (by the victim role of its story), never the person who merely has the most or the
    owner-flagged photographs; (None, []) when the victim has no photograph in the review."""
    people = _victim_first(db, case, V.subject_candidates(db, case, language))
    if not people:
        log.warning("case %s: the victim is not among the people with photographs; no cover subject is chosen", case.id)
        return None, []
    person = people[0]
    return person["entity_key"], [p["asset_id"] for p in person["photos"] if (asset := db.get(VisualAsset, p["asset_id"])) is not None and V.cleared(asset)[0]]


def owners_of_photos(db: Session, case: Case, language: str = "en") -> dict[int, str]:
    """{photograph id: the entity key of the person it belongs to} for every approved photograph of every person of the case (the victim's photographs belong to the victim)."""
    out: dict[int, str] = {}
    people = V.subject_candidates(db, case, language)
    for person in _victim_first(db, case, people) or people:
        for p in person["photos"]:
            if (asset := db.get(VisualAsset, p["asset_id"])) is not None and V.cleared(asset)[0]:
                out.setdefault(p["asset_id"], person["entity_key"])
    return out


async def finish(db: Session, case: Case, approved_by: str, assignment: dict[str, int], override: list[int] | None = None, language: str = "en") -> dict:
    """Record "finished" and make the covers: the owner chose, for each cover (the film's and each Short's), ONE photograph. Each chosen photograph must be an approved one and pass the owner's face rule (exactly one
    visible face, a woman's); it is checked here when it was not before. A photograph the owner names in `override` is used although it does not meet the rule: that is his decision and it is recorded. A cover with no
    photograph chosen is not made (reported). Returns what was made and what was skipped (and why)."""
    override = sorted(set(override or []))
    if not assignment:
        raise PhotoGateError("Choose a photograph for at least one cover.")
    if unknown := [k for k in assignment if k not in KEYS]:
        raise PhotoGateError(f"Unknown covers: {unknown}")
    owners = owners_of_photos(db, case, language)
    if foreign := sorted({i for i in assignment.values() if i not in owners}):
        raise PhotoGateError(f"These photographs are not approved photographs of a person of the case: {foreign}")
    for asset_id in sorted(set(assignment.values()) - set(override)):
        asset = db.get(VisualAsset, asset_id)
        verdict = await FR.inspect(db, case, asset)
        if not verdict["ok"]:
            raise PhotoGateError(f"{asset.asset_code} does not show exactly one face that is a woman's ({verdict['faces']} face(s), {verdict['face_is']}): {verdict['why']}")
    row = db.query(CoverPhotoApproval).filter_by(case_id=case.id).first() or CoverPhotoApproval(case_id=case.id, approved_by=approved_by)
    row.approved_by, row.photo_ids_json = approved_by, json.dumps({"assignment": assignment, "override": [i for i in override if i in assignment.values()]})
    db.add(row)
    db.commit()
    made, skipped = make_covers(db, case, list(ai_config.creative_pack.languages), assignment, owners, override)
    log.info("cover photos finished for case %s: %s covers made, %s skipped", case.id, made, len(skipped))
    return {**status(db, case.id), "made": made, "skipped": skipped}


def record_assignment(db: Session, case: Case, approved_by: str, assignment: dict[str, int], language: str = "en") -> dict:
    """Keep the owner's choice of one photograph per cover (`assignment`: {cover key: photograph id}) without making any cover: the covers are made when he approves the texts. A photograph that does not meet
    the face rule is kept as his own decision (`override`). An empty choice removes the record."""
    if unknown := [k for k in assignment if k not in KEYS]:
        raise PhotoGateError(f"Unknown covers: {unknown}")
    people = V.subject_candidates(db, case, language)
    faces = {p["asset_id"]: bool((p.get("face") or {}).get("ok")) for person in people for p in person["photos"] if (asset := db.get(VisualAsset, p["asset_id"])) is not None and V.cleared(asset)[0]}
    if foreign := sorted({i for i in assignment.values() if i not in faces}):
        raise PhotoGateError(f"These photographs are not approved photographs of a person of the case: {foreign}")
    row = db.query(CoverPhotoApproval).filter_by(case_id=case.id).first()
    if not assignment:
        if row is not None:
            db.delete(row)
            db.commit()
        return status(db, case.id)
    row = row or CoverPhotoApproval(case_id=case.id, approved_by=approved_by)
    row.approved_by, row.photo_ids_json = approved_by, json.dumps({"assignment": assignment, "override": sorted({i for i in assignment.values() if not faces[i]})})
    db.add(row)
    db.commit()
    return status(db, case.id)


def make_covers(db: Session, case: Case, languages: list[str], assignment: dict[str, int], owners: dict[int, str], override: list[int] | None = None) -> tuple[int, list[dict]]:
    """The covers of the given languages (every cover that has a text) with the photograph the owner chose for it: (how many were made, the ones skipped with their reason)."""
    made, skipped = 0, []
    for code in languages:
        current = P.current(db, case.id, code)
        for key in KEYS:
            if key not in current:
                continue
            if key not in assignment:
                skipped.append({"language": code, "key": key, "reason": "no_photo_chosen"})
                continue
            try:
                made += len(V.render(db, case, code, key, subject_entity=owners[assignment[key]], photo_asset_id=assignment[key], face_override=assignment[key] in (override or [])))
            except V.VariantError as exc:
                skipped.append({"language": code, "key": key, "reason": exc.reason if hasattr(exc, "reason") else str(exc)})
            except C.CoverError as exc:          # a title that does not fit its place is reported, never hidden; the other covers go on
                skipped.append({"language": code, "key": key, "reason": str(exc)})
    return made, skipped


def withdraw(db: Session, case_id: int) -> dict:
    db.query(CoverPhotoApproval).filter_by(case_id=case_id).delete()
    db.commit()
    return status(db, case_id)


async def check(db: Session, case: Case, language: str = "en") -> list[dict]:
    """The face rule of every approved photograph of every person (checked now when it was not before). A photograph that shows other faces beside ONE woman's is cut to her face, and the cut photograph is listed
    too: [{asset_id, code, faces, face_is, ok, why, cut_from}]."""
    owners = owners_of_photos(db, case, language)
    assets = [a for a in (db.get(VisualAsset, i) for i in owners) if a is not None]
    verdicts = await FR.inspect_all(db, case, assets)
    out = [{"asset_id": a.id, "code": a.asset_code, "cut_from": None, **{k: verdicts[a.id][k] for k in ("faces", "face_is", "ok", "why")}} for a in assets]
    for a in assets:
        if verdicts[a.id]["ok"] or verdicts[a.id]["female_faces"] != 1:
            continue
        cut = await FR.crop_to_face(db, case, a, owners[a.id])
        if cut is not None and all(row["asset_id"] != cut.id for row in out):
            v = FR.verdict(cut)
            out.append({"asset_id": cut.id, "code": cut.asset_code, "cut_from": a.asset_code, **{k: v[k] for k in ("faces", "face_is", "ok", "why")}})
    return out


async def choose_automatically(db: Session, case: Case, language: str = "en") -> dict | None:
    """The owner's standing rule: the covers show only photographs of the victim with at least one woman on them, and the app chooses them itself (nothing waits for the owner). A photograph with exactly one woman's
    face comes first; the others are used with the face override, which is recorded. The owner's own choice, once he has made one, is never replaced. None when he chose, or when no photograph has a woman on it."""
    if db.query(CoverPhotoApproval).filter_by(case_id=case.id).first() is not None:
        return None
    _, ids = approved_photos(db, case, language)
    assets = [a for a in (db.get(VisualAsset, i) for i in ids) if a is not None]
    verdicts = await FR.inspect_all(db, case, assets)
    with_woman = sorted((a for a in assets if verdicts[a.id]["female_faces"] >= 1), key=lambda a: not verdicts[a.id]["ok"])
    if not with_woman:
        log.warning("case %s: no approved photograph of the victim shows a woman; its covers are not made", case.id)
        return None
    assignment = {key: with_woman[i % len(with_woman)].id for i, key in enumerate(KEYS)}
    override = [a.id for a in with_woman if not verdicts[a.id]["ok"]]
    db.add(CoverPhotoApproval(case_id=case.id, approved_by="app: photographs with a woman on them (owner's rule)", photo_ids_json=json.dumps({"assignment": assignment, "override": override})))
    db.commit()
    return status(db, case.id)


def make_for_language(db: Session, case: Case, language: str) -> dict | None:
    """The owner already chose the photographs of the covers: when he releases the texts of a language, its covers are made at once with his choice (nothing is chosen for him). None while he has not chosen."""
    row = db.query(CoverPhotoApproval).filter_by(case_id=case.id).first()
    assignment = _assignment_of(row)
    if not assignment:
        return None
    made, skipped = make_covers(db, case, [language], assignment, owners_of_photos(db, case, language), _override_of(row))
    log.info("covers of %s made after the release of its texts: %s made, %s skipped", language, made, len(skipped))
    return {"language": language, "made": made, "skipped": skipped}
