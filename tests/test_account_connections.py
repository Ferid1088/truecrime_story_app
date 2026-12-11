"""The account registry of every language: Instagram and Facebook accounts are per language, each Facebook Page is linked to the Instagram account of its own language, no id serves two
languages, an account that does not exist is reported as such, and a token that reaches another language's account is refused. No network: the live checks are made through the Test
connection endpoints and reported separately."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app.meta_publishing.config import meta_config
from app.meta_publishing.connection import ConnectError, InstagramConnection
from app.meta_publishing.token import TokenStore
from app.publishing.connections import connection_table

EXPECTED = {
    "fa": ("17841431693135313", "radekhamush", "1524968800689127"),
    "en": ("17841466656462894", "clue.vera", "1551002194753910"),
    "de": ("17841466157044582", "fall.spur", "1403440062859312"),
    "es": ("17841431226692428", "traslapista_es", "1477145145482321"),
    "tr": ("17841416979919467", "gizliizler_tr", "1459751813891517"),
    "fr": ("17841475882060733", "pistescachees_fr", "1557881880736285"),
    "it": ("17841468911614549", "tracce_nascoste_it", "1402080462997934"),
    "pt": ("17841453817654140", "pistasocultas_br", "1513277728525587"),
    "ar": ("17841468521777363", "atharkhafi_ar", "1393916793811798"),
}


def test_each_language_maps_to_its_own_instagram_account_and_facebook_page():
    config = meta_config()
    for language, (ig_id, username, page_id) in EXPECTED.items():
        assert (config.instagram.accounts[language].ig_account_id, config.instagram.accounts[language].username) == (ig_id, username)
        assert config.facebook.pages[language].page_id == page_id and config.facebook.pages[language].linked_instagram_id == ig_id
    assert set(config.instagram.accounts) == set(config.facebook.pages) == set(EXPECTED)


def test_no_account_id_serves_two_languages():
    config = meta_config()
    ids = [a.ig_account_id for a in config.instagram.accounts.values()] + [p.page_id for p in config.facebook.pages.values()]
    assert len(ids) == len(set(ids))


def test_a_language_without_an_instagram_account_is_refused():
    with pytest.raises(ValueError, match="no Instagram account is configured for 'xx'"):
        meta_config().instagram.for_language("xx")
    assert meta_config().instagram.for_language("de").account.username == "fall.spur"


def test_a_token_that_reaches_another_languages_account_is_refused(tmp_path, monkeypatch):
    monkeypatch.delenv(meta_config().instagram.token_env, raising=False)
    settings = meta_config().instagram.for_language("en").model_copy(deep=True)
    settings.token_file, settings.connection.state_file = str(tmp_path / "token"), str(tmp_path / "state_{language}.json")
    TokenStore(settings).set("A" * 40)
    german = meta_config().instagram.accounts["de"]

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/me/permissions"):
            return httpx.Response(200, json={"data": [{"permission": p, "status": "granted"} for p in settings.required_permissions]})
        return httpx.Response(200, json={"id": german.ig_account_id, "username": german.username})

    with pytest.raises(ConnectError) as caught:
        asyncio.run(InstagramConnection(settings, transport=httpx.MockTransport(handle)).test())
    assert caught.value.reason == "account_mismatch" and "clue.vera" in str(caught.value)


def test_the_connection_table_has_every_language_and_platform_with_its_account_ids(db_session):
    rows = {(r["language"], r["platform"]): r for r in connection_table(db_session)}
    assert len(rows) == 30 and {lang for lang, _ in rows} == {"fa", "en", "de", "ar", "es", "it", "fr", "pt", "tr", "sv"}
    assert rows[("pt", "youtube")]["state"] in ("known_not_authenticated", "verified") and rows[("pt", "youtube")]["account_id"] == "UCEonbicYEwp49fsDanl78IA"          # the channel exists since 2026-11-28
    assert rows[("es", "youtube")]["state"] in ("known_not_authenticated", "verified") and rows[("es", "youtube")]["account_id"] == "UCmQ5loYn0cKvl99u62zJvUw"          # the owner gave the channel on 2026-11-27; connected the same day
    assert rows[("sv", "youtube")]["account_id"] == "UCX0f5quDo-uFTvMUoNyvhnA" and rows[("sv", "instagram")]["state"] == "not_created" and rows[("sv", "facebook")]["state"] == "not_created"          # the channel ClueVera Sverige, given by the owner on 2026-12-11
    for language, (ig_id, _, page_id) in EXPECTED.items():
        assert rows[(language, "instagram")]["account_id"] == ig_id and rows[(language, "facebook")]["account_id"] == page_id
        assert rows[(language, "instagram")]["state"] != "verified" or rows[(language, "instagram")]["last_verified"]


def test_a_known_account_without_a_token_is_never_reported_as_verified(db_session, monkeypatch):
    monkeypatch.setattr(TokenStore, "source", lambda self: None)
    rows = {(r["language"], r["platform"]): r for r in connection_table(db_session)}
    for language in EXPECTED:
        for platform in ("instagram", "facebook"):
            assert rows[(language, platform)]["state"] == "known_not_authenticated" and not rows[(language, platform)]["identity_verified"]
