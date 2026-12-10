"""The owner's review of a language's titles and cover texts before any cover of that language is made (config covers.text_review_languages: English, whose owner reads and corrects it; every other language is written from the released English texts).
What he reviews: the film's title, the film's cover text, and for each Short its title and its cover text. He can correct each text; pressing release records a hash of exactly the texts he saw.
A text changed afterwards makes the release void, and `guard` (called when a cover is rendered) refuses until it is released again. Nothing here makes a cover, a voice or a publication."""

from __future__ import annotations

import hashlib
import json
import logging

from sqlalchemy.orm import Session

from app.core.ai_config import ai_config
from app.covers import compose as C
from app.covers import description_draft as DD
from app.covers import proposals as P
from app.covers import theme_gate as TH
from app.db.models import AppSetting, Case, CoverProposal, TextApproval
from app.shortform import clips as SC
from app.utils import utc_now

log = logging.getLogger(__name__)


class TextsNotReleased(Exception):
    """The titles and cover texts of the language wait for the owner."""


class TextError(ValueError):
    pass


class TextLocked(TextError):
    """The film's title is published: it changes only through an explicit title revision (`revise=True`)."""


def required(language: str) -> bool:
    return language in ai_config.covers_settings().text_review_languages


def items(db: Session, case: Case, language: str) -> list[dict]:
    """Every text the owner reviews, in the order of the film: {kind, key, label, text}. `kind` is film_title, cover_text or short_title; `key` is "film", "long" or a clip key."""
    from app.identity.titles import get_identity

    ident = get_identity(db, case.id, language)
    out = [{"kind": "film_title", "key": "film", "label": "Film title", "text": (ident.editorial_title if ident is not None else "") or ""}]
    current = P.current(db, case.id, language)
    out.append({"kind": "cover_text", "key": "long", "label": "Film cover text", "text": current["long"].title if "long" in current else ""})
    clips = {row.clip_key: row for row in SC.clips_of(db, case.id, language)}
    for key in ai_config.creative_pack.clip_keys:
        script = json.loads(clips[key].script_json or "{}") if key in clips else {}
        out.append({"kind": "short_title", "key": key, "label": f"Short {key[1:]} title", "text": (script.get("package") or {}).get("title") or ""})
        out.append({"kind": "cover_text", "key": key, "label": f"Short {key[1:]} cover text", "text": current[key].title if key in current else ""})
    out.append({"kind": "description", "key": "film", "label": "YouTube description", "text": DD.get(db, case.id, language)})
    return out


def fingerprint(texts: list[dict]) -> str:
    return hashlib.sha256(json.dumps([[t["kind"], t["key"], t["text"]] for t in texts], ensure_ascii=False).encode("utf-8")).hexdigest()


def paragraphs(text: str) -> str:
    """A description's text: lines trimmed, one blank line between paragraphs."""
    return "\n\n".join(" ".join(p.split()) for p in text.replace("\r", "").split("\n") if p.strip())


def _proposed_key(case_id: int, language: str) -> str:
    return f"texts:proposed:{case_id}:{language}"


def _proposed(db: Session, case_id: int, language: str) -> dict[str, str]:
    """The texts the writer proposed but could not store (the title of a published film): {text id: proposed text}, shown beside the text until the owner takes or replaces it."""
    row = db.get(AppSetting, _proposed_key(case_id, language))
    return json.loads(row.value_json) if row is not None else {}


def _keep_proposed(db: Session, case_id: int, language: str, kept: dict[str, str]) -> None:
    row = db.get(AppSetting, _proposed_key(case_id, language)) or AppSetting(key=_proposed_key(case_id, language))
    row.value_json, row.updated_at = json.dumps(kept, ensure_ascii=False), utc_now()
    db.add(row)
    db.commit()


def _identified(texts: list[dict]) -> list[dict]:
    return [{**t, "id": f"{t['kind']}:{t['key']}"} for t in texts]


def shown(db: Session, case: Case, language: str, texts: list[dict]) -> list[dict]:
    """Show every saved draft, including a refused one, while keeping its approval gate closed."""
    verdicts = TH.verdicts_of(db, case.id, language, _identified(texts))
    out = []
    for t in _identified(texts):
        verdict = verdicts.get(t["id"])
        if not t["text"].strip():
            out.append({**t, "theme": "empty", "withheld": None})
        elif t["kind"] == "cover_text" and (issues := C.title_issues(t["text"])):
            out.append({**t, "theme": "refused", "withheld": issues[0]})
        elif verdict is None:
            out.append({**t, "theme": "unjudged", "withheld": "Not checked against the owner's rule yet (erotic, sexual or betrayal side of the case)."})
        elif not verdict["ok"]:
            out.append({**t, "theme": "refused", "withheld": verdict["why"] or "Not about the erotic, sexual or betrayal side of the case."})
        else:
            out.append({**t, "theme": "ok", "withheld": None})
    proposed = _proposed(db, case.id, language)
    return [{**item, "proposed": proposed.get(item["id"])} for item in out]


def status(db: Session, case: Case, language: str) -> dict:
    texts = items(db, case, language)
    row = db.query(TextApproval).filter_by(case_id=case.id, language=language).first()
    valid = row is not None and row.texts_hash == fingerprint(texts)
    return {"language": language, "required": required(language), "released": valid, "changed_since_release": row is not None and not valid, "released_by": row.approved_by if row else None,
            "released_at": row.approved_at.isoformat() if row else None, "items": shown(db, case, language, texts)}


def guard(db: Session, case: Case, language: str) -> None:
    """Refuses unless the language needs no review or its texts are released exactly as they are now."""
    if required(language) and not status(db, case, language)["released"]:
        raise TextsNotReleased(f"The {language} titles and cover texts wait for your review: correct them if needed and release them first.")


def guard_cover(db: Session, case: Case, language: str) -> None:
    """The guard of every path that makes, previews or approves a cover: a cover error (the covers' own refusal) while the language's texts wait for the owner."""
    try:
        guard(db, case, language)
    except TextsNotReleased as exc:
        raise C.CoverError(str(exc)) from exc


def edit(db: Session, case: Case, language: str, kind: str, key: str, text: str, *, revise: bool = False) -> dict:
    """The owner's correction of one text. A cover text becomes a newer proposal (source owner, kept by every later run); a Short's title is written into its clip; the film's title goes through the
    film's identity (refused with `TextLocked` for a film that is already published unless `revise` asks for the explicit title revision)."""
    text = paragraphs(text) if kind == "description" else " ".join(text.split())
    if not text:
        raise TextError("a text cannot be empty")
    if kind == "cover_text":
        row = P.current(db, case.id, language).get(key)
        if row is None:
            raise TextError(f"there is no {language} cover {key} to correct")
        db.add(CoverProposal(case_id=case.id, language=language, cover_key=key, kind=row.kind, version=row.version + 1, source="owner", status="open", title=text, scene_prompt=row.scene_prompt,
                             image_id=row.image_id, confidence=None, reason="corrected by the owner in the text review", validation_json=json.dumps({"issues": []})))
    elif kind == "short_title":
        clip = next((r for r in SC.clips_of(db, case.id, language) if r.clip_key == key), None)
        if clip is None:
            raise TextError(f"there is no {language} Short {key}")
        script = json.loads(clip.script_json or "{}")
        script["package"] = {**(script.get("package") or {}), "title": text}
        clip.script_json = json.dumps(script, ensure_ascii=False)
    elif kind == "description":
        DD.put(db, case.id, language, text)
    elif kind == "film_title":
        from app.identity.titles import TitleLocked, sync_identity

        try:
            sync_identity(db, case, language, title=text, revise=revise)
        except TitleLocked as exc:
            raise TextLocked(str(exc)) from exc
    else:
        raise TextError(f"unknown text kind {kind}")
    if (kept := _proposed(db, case.id, language)).pop(f"{kind}:{key}", None) is not None:          # the owner's own text replaces a proposal
        _keep_proposed(db, case.id, language, kept)
    db.commit()
    return status(db, case, language)


def release(db: Session, case: Case, language: str, approved_by: str = "owner") -> dict:
    """The owner releases the texts exactly as they are now."""
    if not required(language):
        raise TextError(f"{language} needs no text review")
    texts = items(db, case, language)
    if empty := [t["label"] for t in texts if not t["text"].strip()]:
        raise TextError(f"These texts are empty: {', '.join(empty)}")
    if held := [t["label"] for t in shown(db, case, language, texts) if t["theme"] != "ok"]:
        raise TextError(f"These texts are not about the erotic, sexual or betrayal side of the case (or were not checked yet): {', '.join(held)}")
    row = db.query(TextApproval).filter_by(case_id=case.id, language=language).first() or TextApproval(case_id=case.id, language=language, approved_by=approved_by, texts_hash="")
    row.approved_by, row.texts_hash, row.texts_json = approved_by, fingerprint(texts), json.dumps(texts, ensure_ascii=False)
    db.add(row)
    db.commit()
    return status(db, case, language)


def withdraw(db: Session, case: Case, language: str) -> dict:
    db.query(TextApproval).filter_by(case_id=case.id, language=language).delete()
    db.commit()
    return status(db, case, language)


async def edit_checked(db: Session, case: Case, language: str, kind: str, key: str, text: str, gen, *, revise: bool = False) -> dict:
    """Save the owner's draft first; its verdict controls release, never whether the draft survives."""
    text = " ".join(text.split())
    edit(db, case, language, kind, key, text, revise=revise)
    try:
        await TH.judge(db, case, language, gen, [{"id": f"{kind}:{key}", "kind": kind, "text": text}])
    except Exception:
        log.exception("Theme check failed after saving %s text for case %s", language, case.id)
        db.rollback()
    return status(db, case, language)


def _limits(kind: str, language: str | None = None) -> dict:
    """The limits a writer is told. A film title in a known `language` gets what is left of the platform's limit once the status and the channel are added (`title_budget`), as the title gate counts."""
    if kind == "cover_text":
        cfg = ai_config.covers_settings().title
        return {"words_min": cfg["min_words"], "words_max": cfg["max_words"]}
    if kind == "description":
        return {"characters_max": ai_config.covers_settings().description_max_characters, "paragraphs": "two or three short paragraphs, the hook first"}
    if kind == "film_title" and language:
        from app.identity.titles import title_budget

        return {"characters_max": min(ai_config.case_naming.max_chars, title_budget(language))}
    return {"characters_max": ai_config.creative_pack.short_title_max_characters if kind == "short_title" else 100}


async def enforce(db: Session, case: Case, language: str, gen) -> dict:
    """Judges every text of the language and writes each refused one again (`theme_gate.attempts` tries, each judged); what still fails stays withheld and is reported. The new title of a film that is
    already published is not written: it is reported under `locked` with the text that passed the judge, for the owner to revise explicitly."""
    texts = _identified(items(db, case, language))
    verdicts = await TH.judge(db, case, language, gen, [t for t in texts if t["text"].strip()])
    refused = [t for t in texts if t["id"] in verdicts and not verdicts[t["id"]]["ok"]]
    empty = [t for t in texts if not t["text"].strip() and (t["kind"] != "description" or language == ai_config.creative_pack.source_language)]   # another language's description is adapted from the released English one, never written alone
    attempts = ai_config.covers_settings().theme_gate.attempts
    failed, fixed, locked = [], [], []
    for item in [*refused, *empty]:                                      # an empty place is written like a refused text
        reason, done = (verdicts[item["id"]]["why"] if item["id"] in verdicts else "there is no text here yet: write one"), False
        for _ in range(attempts):
            others = [t["text"] for t in items(db, case, language) if t["text"].strip() and t["key"] != item["key"] and t["text"] != item["text"]]
            candidate = await TH.rewrite(db, case, language, gen, item, reason, others, _limits(item["kind"]))
            if item["kind"] == "cover_text" and C.title_issues(candidate):
                reason = C.title_issues(candidate)[0]
                continue
            verdict = (await TH.judge(db, case, language, gen, [{"id": item["id"], "kind": item["kind"], "text": candidate}]))[item["id"]]
            if verdict["ok"]:
                try:
                    edit(db, case, language, item["kind"], item["key"], candidate)
                    fixed.append(item["label"])
                except TextLocked:
                    locked.append({"label": item["label"], "kind": item["kind"], "key": item["key"], "old": item["text"], "proposed": candidate})
                    _keep_proposed(db, case.id, language, {**_proposed(db, case.id, language), item["id"]: candidate})
                done = True
                break
            reason = verdict["why"]
        if not done:
            failed.append(item["label"])
    return {"language": language, "judged": len(texts) - len(empty), "refused": len(refused), "rewritten": fixed, "locked": locked, "failed": failed}
