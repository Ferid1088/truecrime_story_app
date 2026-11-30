"""Owner decision 2026-11-25: a language with no outfit chosen gets one picked at random from its library; the Arabic clothes only for Arabic."""

from types import SimpleNamespace

from app.documentary import outfits as OF


def _library(monkeypatch, slugs, language):
    monkeypatch.setattr(OF, "_registered", lambda lang: tuple(SimpleNamespace(outfit_id=f"{lang}/{slug}") for slug in slugs))
    monkeypatch.setattr(OF, "selected_outfit", lambda db, case_id, lang: None)
    monkeypatch.setattr(OF, "library_photos", lambda db, ref: [{"id": 1, "status": "available", "stance": "sitting"}, {"id": 2, "status": "available", "stance": "unknown"}])
    chosen = []
    monkeypatch.setattr(OF, "apply_choice", lambda db, case_id, lang, key, ids, by: chosen.append((key, ids, by)) or {"outfit": key})
    return chosen


def test_the_arabic_clothes_are_never_picked_for_another_language(monkeypatch):
    chosen = _library(monkeypatch, ["navySuit", "thobeGhutra", "thobeMandarinSneakers"], "en")
    seen = {OF.choose_random(None, 1, "en", pick=lambda options: options[i % len(options)]) for i in range(6)}
    assert seen == {"registry:en/navySuit"} and all(key == "registry:en/navySuit" for key, _, _ in chosen)


def test_the_arabic_clothes_can_be_picked_for_arabic_and_only_usable_photos_are_taken(monkeypatch):
    chosen = _library(monkeypatch, ["navySuit", "thobeGhutra"], "ar")
    assert OF.choose_random(None, 1, "ar", pick=lambda options: options[-1]) == "registry:ar/thobeGhutra"
    assert chosen == [("registry:ar/thobeGhutra", [1], "chosen at random by the app")]


def test_an_outfit_already_chosen_is_not_changed(monkeypatch):
    chosen = _library(monkeypatch, ["navySuit"], "en")
    monkeypatch.setattr(OF, "selected_outfit", lambda db, case_id, lang: object())
    assert OF.choose_random(None, 1, "en") is None and chosen == []
