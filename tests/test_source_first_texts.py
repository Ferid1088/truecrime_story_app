"""Persian first: the owner reviews the Persian titles and cover texts, they gate the Persian covers, and the other languages are made from them after his release."""

import json
from pathlib import Path

import pytest

from app.core.ai_config import ai_config

from app.covers import compose as C
from app.covers import text_gate as TG
from app.db.models import Case
from app.shortform import pack as PK

import uuid


@pytest.fixture
def case(db_session):
    row = Case(canonical_title="Persian first", slug=f"persian-first-{uuid.uuid4().hex[:8]}", language="en")
    db_session.add(row)
    db_session.commit()
    yield row
    db_session.delete(row)
    db_session.commit()


@pytest.fixture
def reviewed(monkeypatch):
    monkeypatch.setattr(ai_config.covers_settings(), "text_review_languages", ["fa"])           # the other tests switch the owner's review off


def _find(node, key):
    if isinstance(node, dict):
        if key in node:
            return node[key]
        for child in node.values():
            if (found := _find(child, key)) is not None:
                return found
    return None


def test_the_owner_reviews_persian_and_the_other_languages_are_made_from_it():
    """Owner decision 2026-12-01 (replacing that of 2026-11-30): Persian is reviewed first and is the source of every other language's titles and cover texts."""
    config = json.loads((Path(__file__).resolve().parents[1] / "config/parameters/covers.json").read_text(encoding="utf-8"))
    assert _find(config, "text_review_languages") == ["fa"] and PK.source_language() == "fa"


def test_persian_texts_that_did_not_pass_the_owners_rule_are_not_handed_to_the_other_languages(db_session, case, reviewed):
    assert PK.settled_source(db_session, case) is None


def test_no_persian_cover_is_made_before_the_owners_release_and_no_other_language_is_held(db_session, case, reviewed):
    with pytest.raises(C.CoverError, match="wait for your review"):
        TG.guard_cover(db_session, case, "fa")
    TG.guard_cover(db_session, case, "de")
    TG.guard_cover(db_session, case, "en")


def _status(items, required, released):
    return lambda db, c, lang: {"items": items, "required": required, "released": released}


def test_the_persian_texts_are_handed_on_once_every_one_passed_the_rule_and_the_owner_released_them(db_session, case, monkeypatch):
    ok = [{"kind": "film_title", "key": "film", "text": "A title", "theme": "ok"}, {"kind": "cover_text", "key": "long", "text": "A cover", "theme": "ok"}]
    handed = {"film_title": "A title", "film_cover_text": "A cover", "shorts": {}}
    monkeypatch.setattr(TG, "status", _status(ok, required=True, released=True))
    assert PK.settled_source(db_session, case) == handed
    monkeypatch.setattr(TG, "status", _status(ok, required=True, released=False))
    assert PK.settled_source(db_session, case) is None                                          # not released by the owner yet
    monkeypatch.setattr(TG, "status", _status(ok, required=False, released=False))
    assert PK.settled_source(db_session, case) == handed                                        # a source language that needs no review
    refused = [ok[0], {"kind": "cover_text", "key": "long", "text": "", "theme": "refused"}]
    monkeypatch.setattr(TG, "status", _status(refused, required=True, released=True))
    assert PK.settled_source(db_session, case) is None
