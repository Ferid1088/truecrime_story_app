"""Provider-boundary verification.

TrueCrime Search Engine = Brave Search/fetch/index (infrastructure, no LLM).
APIMaster               = ALL intelligence (generation/analysis/critique/
                          query-planning/reranking/embeddings).

These tests pin the boundary: role routing, registry selection,
                          no-fallback boundary, telemetry stamping and cost split.
"""
import asyncio
import json
from unittest.mock import patch

import httpx
import pytest

from app.core.ai_config import (
    AIConfig,
    GENERATION_ROLES,
    REQUIRED_ROLES,
    RESEARCH_ROLES,
    ai_config,
)
from app.providers.generation import get_generation_provider
from app.providers.generation.apimaster import APIMasterGenerationProvider
from app.providers.generation.base import GenerationResult


def test_brave_health_is_cached(monkeypatch):
    from app.research_engine.search_adapters import brave

    calls = []

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, *args, **kwargs):
            calls.append((args, kwargs))
            return httpx.Response(200, json={"web": {"results": [{"url": "https://one"},
                                                          {"url": "https://two"},
                                                          {"url": "https://three"}]}})

    brave._health_cache.clear()
    monkeypatch.setattr(brave.httpx, "AsyncClient", lambda **kwargs: FakeClient())
    backend = brave.BraveSearchBackend("test-key", "https://search", health_cache_seconds=30)
    assert asyncio.run(backend.health())["healthy"]
    assert asyncio.run(backend.health())["healthy"]
    assert len(calls) == 1
    params = calls[0][1]["params"]
    assert params["q"] == "recent true crime investigation case"
    assert "count" in params and params["q"] == "recent true crime investigation case"


def test_brave_health_is_degraded_with_fewer_than_three_results(monkeypatch):
    from app.research_engine.search_adapters import brave

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, *args, **kwargs):
            return httpx.Response(200, json={"web": {"results": [{"url": "https://one"}]}})

    brave._health_cache.clear()
    monkeypatch.setattr(brave.httpx, "AsyncClient", lambda **kwargs: FakeClient())
    health = asyncio.run(brave.BraveSearchBackend("test-key", "https://search").health())
    assert health["healthy"] is False
    assert health["status"] == "degraded"
    assert health["result_count"] == 1


def test_brave_recorded_response_maps_web_results_and_never_logs_key(monkeypatch, caplog):
    from app.research_engine.search_adapters import brave

    class FakeClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return None
        async def get(self, url, **kwargs):
            assert url.endswith("/res/v1/web/search")
            assert self.kwargs["headers"]["X-Subscription-Token"] == "recorded-brave-key"
            assert kwargs["params"]["count"] == 3
            assert len(kwargs["params"]["q"].split()) <= 8
            return httpx.Response(200, json={"web": {"results": [
                {"title": "A case", "url": "https://news.example/case",
                 "description": "A reported investigation"}]}})

    monkeypatch.setattr(brave.httpx, "AsyncClient", FakeClient)
    backend = brave.BraveSearchBackend("recorded-brave-key", result_count=3)
    result = asyncio.run(backend.search("case", "en", limit=3))
    assert result[0].backend == "brave"
    assert result[0].title == "A case"
    assert "recorded-brave-key" not in caplog.text


def test_brave_honors_retry_after_and_reports_attempt_diagnostics(monkeypatch):
    from app.research_engine.search_adapters import brave

    calls = []
    sleeps = []

    class FakeClient:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return None
        async def get(self, *args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                return httpx.Response(429, headers={"Retry-After": "2"})
            return httpx.Response(200, json={"web": {"results": [
                {"title": "A", "url": "https://example.test/a"}]}})

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    monkeypatch.setattr(brave.httpx, "AsyncClient", lambda **kwargs: FakeClient())
    monkeypatch.setattr(brave.asyncio, "sleep", fake_sleep)
    backend = brave.BraveSearchBackend("test-key", min_interval_s=0)
    result = asyncio.run(backend.search("one two three four five six seven eight nine", "en"))
    assert result and len(calls) == 2
    assert sleeps == pytest.approx([2.0], abs=0.01)
    assert backend.last_search_diagnostics["retries"] == 1
    assert backend.last_search_diagnostics["attempts"][0]["http_status"] == 429


def test_brave_omits_search_lang_for_a_language_outside_the_catalog(monkeypatch):
    """Regression for the live incident on 2026-10-23: discovery sent
    language="other" (the UI's catch-all bucket), which used to be guessed
    into search_lang="ot" and got HTTP 422 from Brave. The param must be
    left off the request instead."""
    from app.research_engine.search_adapters import brave

    seen_params = []

    class FakeClient:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return None
        async def get(self, *args, **kwargs):
            seen_params.append(kwargs["params"])
            return httpx.Response(200, json={"web": {"results": [
                {"title": "A", "url": "https://example.test/a"}]}})

    monkeypatch.setattr(brave.httpx, "AsyncClient", lambda **kwargs: FakeClient())
    backend = brave.BraveSearchBackend("test-key", min_interval_s=0)
    asyncio.run(backend.search("case", "other"))
    assert "search_lang" not in seen_params[0]


def test_brave_422_is_reported_as_invalid_request_not_empty_results(monkeypatch):
    """A 422 (Brave rejected our request parameters) must never read like a
    legitimate empty result: it fails on the first attempt (no retry, unlike
    429/5xx) and the message names the HTTP status, not just "0 results"."""
    from app.research_engine.search_adapters import brave

    calls = []

    class FakeClient:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return None
        async def get(self, *args, **kwargs):
            calls.append(1)
            return httpx.Response(422, json={
                "type": "ErrorResponse",
                "error": {"status": 422, "detail": "Unable to validate request parameter(s)",
                          "meta": {"errors": [{"loc": ["query", "search_lang"], "input": "ot"}]}},
            })

    monkeypatch.setattr(brave.httpx, "AsyncClient", lambda **kwargs: FakeClient())
    backend = brave.BraveSearchBackend("test-key", min_interval_s=0)
    with pytest.raises(brave.SearchError) as exc_info:
        asyncio.run(backend.search("case", "en"))
    assert len(calls) == 1
    assert "422" in str(exc_info.value)
    assert "0 results" not in str(exc_info.value)
    assert exc_info.value.details["http_status"] == 422
    assert not exc_info.value.details.get("rate_limited")


def test_brave_rate_limit_after_retry_books_the_retry_not_zero(monkeypatch):
    """A 429 that is still a 429 after the one retry must report retries=1,
    not retries=0 — the ledger must book the retry as a retry, never as if
    only the original attempt happened."""
    from app.research_engine.search_adapters import brave

    calls = []

    class FakeClient:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return None
        async def get(self, *args, **kwargs):
            calls.append(1)
            return httpx.Response(429)

    monkeypatch.setattr(brave.httpx, "AsyncClient", lambda **kwargs: FakeClient())
    backend = brave.BraveSearchBackend("test-key", min_interval_s=0)
    with pytest.raises(brave.SearchError) as exc_info:
        asyncio.run(backend.search("case", "en"))
    assert len(calls) == 2
    assert exc_info.value.details["retries"] == 1
    assert exc_info.value.details["rate_limited"] is True


def test_brave_retries_once_on_rate_limit_and_zero_results_are_unavailable(monkeypatch):
    from app.research_engine.search_adapters import brave
    calls = []

    class FakeClient:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return None
        async def get(self, *args, **kwargs):
            calls.append(1)
            return httpx.Response(429) if len(calls) == 1 else httpx.Response(200, json={"web": {"results": []}})

    monkeypatch.setattr(brave.httpx, "AsyncClient", lambda **kwargs: FakeClient())
    with pytest.raises(Exception, match="search unavailable"):
        asyncio.run(brave.BraveSearchBackend("test-key").search("case", "en"))
    assert len(calls) == 2


def _raw_config() -> dict:

    from app.core.ai_config import load_raw_config

    return load_raw_config()


# ---------------------------------------------------------------------------
# 1-7 — Role routing
# ---------------------------------------------------------------------------


def test_research_provider_is_search_engine_not_llm():
    res = ai_config.research_provider()
    assert res.type == "search_engine"
    assert res.secret_env is None  # no LLM credentials for discovery


def test_generation_roles_route_to_apimaster():
    gen = ai_config.generation_provider()
    for role in GENERATION_ROLES:
        assert ai_config.provider_for_role(role) == "generation"
        model = ai_config.model_for(role)
        assert model in gen.models.values()
        assert "/" not in model  # bare APIMaster IDs


def test_every_required_role_is_routed():
    for role in REQUIRED_ROLES:
        assert ai_config.provider_for_role(role) in ("research", "generation")
        assert ai_config.model_for(role)


def test_specific_role_ownership():
    gen = ai_config.generation_provider()
    assert ai_config.model_for("story_director") == gen.models["premium"]
    assert ai_config.model_for("language_draft_writer") == gen.models["sol"]      # owner decision 2026-12-06: not written by Flash
    assert ai_config.model_for("language_rewrite_writer") == gen.models["sol"]
    assert ai_config.model_for("fact_extractor") == gen.models["premium"]
    assert ai_config.model_for("evidence_verifier") == gen.models["cheap"]
    # Research intelligence roles route to research_intelligence —
    # through the GENERATION provider, never the search engine.
    assert ai_config.model_for("research_query_planner") == \
        gen.models["research_intelligence"]
    assert ai_config.model_for("result_reranker") == \
        gen.models["research_intelligence"]
    assert ai_config.model_for("case_discovery_agent") == \
        gen.models["research_intelligence"]


def test_role_sets_are_disjoint_and_complete():
    assert RESEARCH_ROLES & GENERATION_ROLES == set()
    assert RESEARCH_ROLES | GENERATION_ROLES == REQUIRED_ROLES


# ---------------------------------------------------------------------------
# 8-9 — Registry isolation
# ---------------------------------------------------------------------------


def test_generation_provider_is_apimaster():
    from app.providers.generation.recorded import RecordedE2EGenerationProvider

    provider = get_generation_provider()
    assert isinstance(provider, RecordedE2EGenerationProvider)
    assert APIMasterGenerationProvider.name == "apimaster"


def test_research_roles_absent_from_generation_section():
    raw = _raw_config()
    gen_routing = raw["generation_providers"]["apimaster"]["routing"]
    assert not (set(gen_routing) & RESEARCH_ROLES)


def test_research_section_declares_engine_type():
    raw = _raw_config()
    res = raw["research_providers"]["truecrime"]
    assert res["type"] == "search_engine"
    assert "routing" not in res or not res["routing"]
    assert "models" not in res or not res["models"]


def test_generation_routing_unknown_role_fails():
    raw = _raw_config()
    raw["generation_providers"]["apimaster"]["routing"][
        "nonexistent_role"
    ] = "cheap"
    with pytest.raises(ValueError):
        AIConfig.model_validate(raw)


def test_generation_routing_unknown_alias_fails():
    raw = _raw_config()
    raw["generation_providers"]["apimaster"]["routing"]["fact_extractor"] = \
        "missing_alias"
    with pytest.raises(ValueError):
        AIConfig.model_validate(raw)


# ---------------------------------------------------------------------------
# 10-13 — APIMaster provider behaviour (mocked HTTP)
# ---------------------------------------------------------------------------


def _provider() -> APIMasterGenerationProvider:
    p = object.__new__(APIMasterGenerationProvider)
    p.base_url = ai_config.generation_provider().base_url.rstrip("/")
    p.api_key = "apk-test-key"
    return p


def test_apimaster_health_ok():
    provider = _provider()

    async def fake_available():
        return {"gpt-5.6-luna", "gemini-3.8-flash", "claude-sonnet-5-5"}, set()

    with patch.object(provider, "_models_available", side_effect=fake_available):
        status = asyncio.run(provider.provider_status())
    assert status["provider"] == "apimaster"
    assert status["role"] == "generation"
    assert status["status"] == "ok"
    assert status["authorized"] is True
    assert status["models_missing"] == []


def test_apimaster_missing_key():
    provider = _provider()
    provider.api_key = ""
    status = asyncio.run(provider.provider_status())
    assert status["status"] == "missing_key"
    assert status["configured"] is False


def test_apimaster_missing_model_flagged():
    provider = _provider()

    async def fake_available():
        return {"gpt-5.6-luna"}, {"gemini-3.8-flash", "claude-sonnet-5-5"}

    with patch.object(provider, "_models_available", side_effect=fake_available):
        status = asyncio.run(provider.provider_status())
    assert status["status"] == "models_missing"
    assert "gemini-3.8-flash" in status["models_missing"]


def test_apimaster_structured_output():
    provider = _provider()

    async def good(model, system, user, gen):
        return json.dumps({"claims": []}), model, {
            "input_tokens": 10, "output_tokens": 5, "total_tokens": 15,
        }

    with patch.object(provider, "_chat", side_effect=good):
        data, res = asyncio.run(
            provider.generate_structured("fact_extractor", "sys", "user")
        )
    assert data == {"claims": []}
    assert res.provider == "apimaster"
    assert res.total_tokens == 15


def test_apimaster_json_repair_then_parse():
    """The shared OpenAI-compat layer repairs malformed JSON via a
    follow-up call before giving up."""
    provider = _provider()
    calls = []

    async def flaky(model, system, user, gen):
        calls.append(model)
        if len(calls) == 1:
            return "not json", model, {}
        return '{"ok": true}', model, {}

    with patch.object(provider, "_chat", side_effect=flaky):
        data, res = asyncio.run(
            provider.generate_structured("fact_extractor", "sys", "user")
        )
    assert data == {"ok": True}
    assert len(calls) == 2


def test_a_model_the_gateway_refuses_for_a_moment_is_asked_again_before_the_call_fails(monkeypatch):
    """APIMaster answered 404 'model unavailable' for gemini-3.8-flash now and then: the call is asked again after a pause, up to limits.generation."""
    from app.providers.generation.base import GenerationError

    monkeypatch.setattr(ai_config.limits_settings().generation, "transient_retries", 3)
    provider = _provider()
    pauses, calls = [], []

    async def fake_sleep(seconds):
        pauses.append(seconds)

    async def unavailable_twice(model, system, user, gen, **kw):
        calls.append(model)
        if len(calls) <= 2:
            raise GenerationError("model_unavailable", "APIMaster model unavailable (404).")
        return "answer", model, {}

    monkeypatch.setattr("app.providers.generation.openai_compat.asyncio.sleep", fake_sleep)
    with patch.object(provider, "_chat", side_effect=unavailable_twice):
        res = asyncio.run(provider.generate_text("fact_extractor", "sys", "user"))
    assert res.text == "answer" and len(calls) == 3 and pauses == [5.0, 15.0]


def test_a_gateway_that_keeps_refusing_fails_the_call_after_the_configured_retries(monkeypatch):
    from app.core.ai_config import ai_config as cfg
    from app.providers.generation.base import GenerationError

    monkeypatch.setattr(ai_config.limits_settings().generation, "transient_retries", 3)
    provider = _provider()
    calls = []

    async def no_sleep(seconds):
        return None

    async def always_unavailable(model, system, user, gen, **kw):
        calls.append(model)
        raise GenerationError("model_unavailable", "APIMaster model unavailable (404).")

    monkeypatch.setattr("app.providers.generation.openai_compat.asyncio.sleep", no_sleep)
    with patch.object(provider, "_chat", side_effect=always_unavailable):
        with pytest.raises(GenerationError, match="model unavailable"):
            asyncio.run(provider.generate_text("fact_extractor", "sys", "user"))
    assert len(calls) >= 1 + cfg.limits_settings().generation.transient_retries


# ---------------------------------------------------------------------------
# 14-17 — Fallback is provider-scoped
# ---------------------------------------------------------------------------


def test_generation_fallback_within_apimaster_models():
    gen = ai_config.generation_provider()
    for role in GENERATION_ROLES:
        for fb in ai_config.fallback_models_for(role):
            assert fb in gen.models.values()
            assert "/" not in fb


def test_fallbacks_stay_within_generation_models():
    gen = ai_config.generation_provider()
    for role in GENERATION_ROLES:
        for fb in ai_config.fallback_models_for(role):
            assert fb in gen.models.values()


def test_all_role_models_are_declared_generation_models():
    """Every routed role resolves to a declared APIMaster alias —
    no model ID can silently appear from elsewhere."""
    gen = ai_config.generation_provider()
    for role in REQUIRED_ROLES:
        assert ai_config.model_for(role) in gen.models.values()


# ---------------------------------------------------------------------------
# 18-20 — Telemetry / historical compat
# ---------------------------------------------------------------------------


def test_agent_run_stamps_apimaster(db_session):
    from app.services.tracking import record_run, stamp_run

    run = record_run(db_session, None, "T", "completed")
    res = GenerationResult(
        text="x", model="gemini-3.8-flash", provider="apimaster",
        input_tokens=10, output_tokens=5, total_tokens=15,
        cost_usd=0.0002,
    )
    stamp_run(run, res, "fact_extractor")
    db_session.commit()
    assert run.provider == "apimaster"
    assert run.model == "gemini-3.8-flash"
    assert run.estimated_cost_usd == 0.0002


def test_historical_provider_rows_render(client, db_session):
    """provider='devin'/'openrouter' rows remain listable."""
    from app.services.tracking import record_run

    for prov in ("devin", "openrouter", "apimaster"):
        run = record_run(db_session, None, "T", "completed")
        run.provider = prov
        run.model = "legacy"
    db_session.commit()
    rows = client.get("/api/agent-runs").json()
    providers = {r["provider"] for r in rows}
    assert {"devin", "openrouter", "apimaster"} <= providers


def test_settings_shows_engine_and_llm(client):
    body = client.get("/api/settings/status").json()
    assert body["generation"]["provider"] == "apimaster"
    assert body["generation"]["base_url"].startswith("https://apimaster")
    assert body["research"]["provider"] == "truecrime"


# ---------------------------------------------------------------------------
# 21-22 — Env surface / cost split
# ---------------------------------------------------------------------------


def test_env_example_declares_only_current_keys():
    from pathlib import Path

    env_example = (
        Path(__file__).resolve().parents[1] / ".env.example"
    ).read_text()
    assert "TRUECRIME_APIMASTER_API_KEY" in env_example
    assert "BRAVE_SEARCH_API_KEY" in env_example
    # No retired provider credentials (Part 51-52).
    assert "DEVIN_API_KEY" not in env_example


def test_cost_split_by_provider(db_session):
    import uuid

    from app.api.serializers import generation_usage as _generation_usage
    from app.db.models import Case
    from app.services.tracking import record_run
    from app.utils import slugify

    title = f"CostSplit {uuid.uuid4().hex[:8]}"
    case = Case(canonical_title=title, slug=slugify(title), language="en")
    db_session.add(case)
    db_session.commit()

    for prov, cost in (("legacy-provider", 1.0), ("apimaster", 0.5), ("apimaster", 0.25)):
        run = record_run(db_session, case.id, "T", "completed")
        stamp = GenerationResult(
            text="x", model="m", provider=prov,
            input_tokens=1, output_tokens=1, total_tokens=2,
            cost_usd=cost,
        )
        from app.services.tracking import stamp_run
        stamp_run(run, stamp, "fact_extractor")
    db_session.commit()

    usage = _generation_usage(db_session, case.id)
    assert usage["cost_by_provider"]["legacy-provider"]["estimated_cost_usd"] == 1.0
    assert usage["cost_by_provider"]["apimaster"]["calls"] == 2
    assert usage["cost_by_provider"]["apimaster"]["estimated_cost_usd"] == 0.75


# ---------------------------------------------------------------------------
# 23-25 — Hardcoding / audit
# ---------------------------------------------------------------------------


def test_no_hardcoded_provider_names_in_agents():
    from pathlib import Path

    agents_dir = Path(__file__).resolve().parents[1] / "app" / "agents"
    for path in agents_dir.glob("*.py"):
        code = path.read_text()
        assert "apimaster" not in code, f"{path.name} names APIMaster"
        assert "APIMasterGenerationProvider" not in code
        assert "get_research_provider" not in code


def test_no_model_ids_hardcoded_in_app():
    from pathlib import Path

    app_dir = Path(__file__).resolve().parents[1] / "app"
    model_ids = (
        list(ai_config.generation_provider().models.values())
        + list(ai_config.research_provider().models.values())
    )
    for path in app_dir.rglob("*.py"):
        code = path.read_text()
        for mid in model_ids:
            assert mid not in code, f"{path.relative_to(app_dir)} hardcodes {mid}"


def test_research_provider_is_engine_not_apimaster():
    """get_research_provider() returns the search engine — discovery is
    infrastructure, never an LLM vendor call."""
    from app.providers import get_research_provider
    from app.research_engine.provider import TrueCrimeSearchProvider

    assert isinstance(get_research_provider(), TrueCrimeSearchProvider)
    assert ai_config.providers.research == "truecrime"
    assert ai_config.providers.generation == "apimaster"


def test_brave_omits_search_lang_for_languages_it_rejects(monkeypatch):
    """Brave answers HTTP 422 to search_lang=fa; a Persian query without the
    parameter works, so the adapter must not send it."""
    from app.research_engine.search_adapters import brave

    sent = []

    class FakeClient:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return None
        async def get(self, url, **kwargs):
            sent.append(kwargs["params"])
            return httpx.Response(200, json={"web": {"results": [
                {"title": "A", "url": "https://example.test/a"}]}})

    monkeypatch.setattr(brave.httpx, "AsyncClient", lambda **kwargs: FakeClient())
    backend = brave.BraveSearchBackend("test-key", min_interval_s=0)
    asyncio.run(backend.search("قتل بابی فرانکس", "fa"))
    asyncio.run(backend.search("قتل بوبي فرانكس", "ar"))
    assert "search_lang" not in sent[0]
    assert sent[1]["search_lang"] == "ar"


def test_generation_http_error_keeps_the_providers_own_message():
    """Every HTTP 400 looked the same; the gateway says why (context too long,
    bad parameter...) and that message must reach the error."""
    from app.providers.generation.apimaster import APIMasterGenerationProvider

    # no __init__: it refuses to build a real provider inside the test suite
    provider = APIMasterGenerationProvider.__new__(APIMasterGenerationProvider)
    response = httpx.Response(400, json={"error": {
        "message": "This model's maximum context length is 200000 tokens"}},
        request=httpx.Request("POST", "https://gateway.example/v1/chat/completions"))
    error = provider._map_http_error(httpx.HTTPStatusError(
        "bad request", request=response.request, response=response))
    assert error.kind == "provider_error"
    assert "HTTP 400" in str(error)
    assert "maximum context length is 200000 tokens" in str(error)

    plain = httpx.Response(502, text="<html>Bad gateway</html>", request=response.request)
    assert "HTTP 502" in str(provider._map_http_error(httpx.HTTPStatusError(
        "bad", request=response.request, response=plain)))


def test_a_403_keeps_the_gateways_reason_so_quota_and_permission_can_be_told_apart():
    from app.providers.generation.apimaster import APIMasterGenerationProvider

    provider = APIMasterGenerationProvider.__new__(APIMasterGenerationProvider)
    response = httpx.Response(403, json={"error": {"message": "model gpt-x is not allowed"}},
                              request=httpx.Request("POST", "https://gateway.example/v1/chat/completions"))
    error = provider._map_http_error(httpx.HTTPStatusError(
        "forbidden", request=response.request, response=response))
    assert error.kind == "forbidden"
    assert "(403)" in str(error) and "model gpt-x is not allowed" in str(error)

