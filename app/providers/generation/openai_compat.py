"""Shared OpenAI-compatible chat-completions generation provider.

OpenAI-compatible generation providers speak the same wire format; the
concrete subclasses only differ in name, credential env var and base URL
(all from central config). Error kinds are normalized to the
application-level taxonomy so agents and fallback logic never see raw
HTTP details.
"""

import hashlib
import asyncio
import json
import logging
from typing import Any

import httpx

from app.core.ai_config import ai_config
from app.core.concurrency import report_throttle, slot
from app.core.env import env_value
from app.providers.generation import json_repair
from app.providers.generation.base import (
    GenerationError,
    GenerationProvider,
    GenerationResult,
)

log = logging.getLogger(__name__)

# The request id the gateway (new-api) puts on every response; the only route information it gives.
GATEWAY_REQUEST_ID_HEADER = "x-oneapi-request-id"


def cache_write_tokens(usage: dict[str, Any]) -> int | None:
    """Tokens the gateway says it wrote to the prompt cache for this request: the OpenAI-style detail
    when present, else the sum of the Claude cache-creation counters. None = the gateway reported none
    (a missing value, not zero)."""
    detail = (usage.get("prompt_tokens_details") or {}).get("cache_write_tokens")
    if detail is not None:
        return detail
    counters = [usage.get(k) for k in ("claude_cache_creation_5_m_tokens", "claude_cache_creation_1_h_tokens")]
    reported = [c for c in counters if c is not None]
    return sum(reported) if reported else None


def _sum_optional[N: (int, float)](a: N | None, b: N | None) -> N | None:
    """Sum two provider-reported usage values, None meaning "not reported"
    rather than zero; None only when neither side reported anything."""
    if a is None and b is None:
        return None
    return (a or 0) + (b or 0)

# Failure kinds where falling back to a configured fallback model is
# legitimate. Credential failures (unauthorized/forbidden) and invalid
# model output never trigger fallback — a bad key is not a bad model,
# and quality failures must stay visible.
_FALLABLE_KINDS = {
    "model_unavailable", "rate_limited", "provider_error", "timeout"
}


def _content_risk_fallback(error: GenerationError) -> bool:
    """A gateway content-risk 403 may be retried on the configured independent reviewer.
    Credential and ordinary permission failures must still fail visibly."""
    if error.kind != "forbidden":
        return False
    message = str(error).lower()
    return any(marker in message for marker in ("risk", "风险", "内容审计", "content audit"))


class OpenAICompatibleGenerationProvider(GenerationProvider):
    """Chat-completions client for any OpenAI-compatible API."""

    name = "openai-compatible"
    # Human-readable provider label used in error messages.
    label = "Provider"
    # Extra per-request body fields a gateway requires (none by default).
    extra_body: dict[str, Any] = {}
    # Endpoint paths (OpenAI-compatible defaults; subclasses may override).
    models_path = "/models"
    chat_path = "/chat/completions"
    # Set by __init__ for a second gateway; otherwise the active provider's (connections.json).
    secret_env: str | None = None
    inactivity_timeout_s: float | None = None
    model_map: dict[str, str] = {}

    def __init__(self, endpoint=None):
        """`endpoint`: another gateway than the active provider (a GenerationFailoverConfig: its name, address, key and timeout); the models
        and their settings are the active provider's either way."""
        from app.core.provider_guard import guard_real_provider
        if endpoint is not None:
            self.name, self.label = endpoint.name, endpoint.label
        guard_real_provider(self.name)
        provider_cfg = endpoint or ai_config.generation_provider()
        self.base_url = provider_cfg.base_url.rstrip("/")
        self.secret_env = provider_cfg.secret_env
        self.api_key = env_value(provider_cfg.secret_env)
        self.inactivity_timeout_s = provider_cfg.inactivity_timeout_s
        if endpoint is not None:
            self.model_map = dict(endpoint.models)

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _headers(self) -> dict[str, str]:
        if not self.api_key:
            raise GenerationError(
                "missing_key",
                f"{self.secret_env or ai_config.generation_provider().secret_env} is not configured.",
            )
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def _map_http_error(self, e: httpx.HTTPStatusError) -> GenerationError:
        code = e.response.status_code
        if code == 401:
            return GenerationError(
                "unauthorized", f"{self.label} API key rejected (401)."
            )
        if code in (402, 403):
            return GenerationError(
                "forbidden",
                f"{self.label} permission/quota failure ({code}){self._provider_message(e)}."
            )
        if code == 404:
            return GenerationError(
                "model_unavailable", f"{self.label} model unavailable (404)."
            )
        if code == 429:
            return GenerationError(
                "rate_limited", f"{self.label} rate limit exceeded (429)."
            )
        return GenerationError(
            "provider_error", f"{self.label} error (HTTP {code}){self._provider_message(e)}."
        )

    @staticmethod
    def _provider_message(e: httpx.HTTPStatusError) -> str:
        """The gateway's own explanation (JSON error.message), short; a body that
        is not JSON carries nothing worth showing."""
        try:
            message = (e.response.json().get("error") or {}).get("message")
        except (ValueError, AttributeError):
            return ""
        return f": {message[:300]}" if isinstance(message, str) and message else ""

    async def check_health(self) -> bool:
        """Minimal safe request: GET /models (no key value exposed)."""
        if not self.api_key:
            return False
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                r = await client.get(
                    f"{self.base_url}{self.models_path}",
                    headers=self._headers(),
                )
            return r.status_code == 200
        except (httpx.HTTPError, GenerationError):
            return False

    async def _models_available(self) -> tuple[set[str], set[str]] | None:
        """(available, missing) among configured model IDs, via GET /models.
        None when the listing itself fails."""
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                r = await client.get(
                    f"{self.base_url}{self.models_path}",
                    headers=self._headers(),
                )
            if r.status_code != 200:
                return None
            data = r.json()
            raw = data.get("data", data if isinstance(data, list) else [])
            listed = {m.get("id") for m in raw if isinstance(m, dict)}
            configured = set(ai_config.generation_provider().models.values())
            return configured & listed, configured - listed
        except (httpx.HTTPError, ValueError, GenerationError):
            return None

    async def provider_status(self) -> dict:
        """Classified provider health: configured / reachable / authorized
        are separate facts; model availability is verified against
        GET /models (Part 7-8). Never exposes the key."""
        base = {
            "provider": self.name,
            "role": "generation",
            "configured": False,
            "reachable": False,
            "authorized": None,
            "models_available": [],
            "models_missing": [],
            "status": "not_configured",
        }
        if not self.api_key:
            return {**base, "status": "missing_key"}
        base["configured"] = True
        availability = await self._models_available()
        if availability is None:
            # Distinguish unreachable from unauthorized.
            try:
                async with httpx.AsyncClient(timeout=30) as client:
                    r = await client.get(
                        f"{self.base_url}{self.models_path}",
                        headers=self._headers(),
                    )
                if r.status_code == 401:
                    return {**base, "reachable": True, "authorized": False,
                            "status": "unauthorized"}
                if r.status_code == 403:
                    return {**base, "reachable": True, "authorized": False,
                            "status": "forbidden"}
                return {**base, "reachable": True, "status": "provider_error",
                        "detail": f"models HTTP {r.status_code}"}
            except (httpx.HTTPError, GenerationError):
                return {**base, "status": "unreachable"}
        available, missing = availability
        base["reachable"] = True
        base["authorized"] = True
        base["models_available"] = sorted(available)
        base["models_missing"] = sorted(missing)
        # Missing configured models is a defect — surfaced, not
        # silently substituted (Part 7).
        base["status"] = "models_missing" if missing else "ok"
        return base

    @staticmethod
    def _system_message(model: str, system: str, prefix: str | None) -> dict[str, Any]:
        """The system message. A stable `prefix` goes first so a repeated prefix is
        a repeated prompt start; a model that caches by marker gets the marker on it."""
        if not prefix:
            return {"role": "system", "content": system}
        if ai_config.capabilities_of(model).prompt_caching == "cache_control":
            return {"role": "system", "content": [
                {"type": "text", "text": prefix, "cache_control": {"type": "ephemeral"}},
                {"type": "text", "text": system},
            ]}
        return {"role": "system", "content": f"{prefix}\n\n{system}"}

    @staticmethod
    def _request_options(model: str, gen, cache_key: str | None) -> dict[str, Any]:
        """Per-request fields a model's declared capabilities allow."""
        caps = ai_config.capabilities_of(model)
        options: dict[str, Any] = {}
        if gen.reasoning_effort and (caps.reasoning_effort or gen.send_reasoning_effort):
            options["reasoning_effort"] = gen.reasoning_effort
        if cache_key and caps.prompt_caching == "prompt_cache_key":
            options["prompt_cache_key"] = cache_key
        return options

    async def _post_stream(self, client: httpx.AsyncClient, body: dict[str, Any]) -> dict[str, Any]:
        """A streamed completion folded into the shape of a non-streamed response."""
        parts: list[str] = []
        finish = usage = identifier = reported_model = request_id = None
        async with client.stream("POST", f"{self.base_url}{self.chat_path}",
                                 headers=self._headers(), json=body) as r:
            request_id = r.headers.get(GATEWAY_REQUEST_ID_HEADER)
            if r.status_code >= 400:
                await r.aread()
                r.raise_for_status()
            async for line in r.aiter_lines():
                if not line.startswith("data:") or line.strip() == "data: [DONE]":
                    continue
                try:
                    chunk = json.loads(line[5:])
                except ValueError:
                    continue
                identifier = chunk.get("id") or identifier
                reported_model = chunk.get("model") or reported_model
                usage = chunk.get("usage") or usage
                for choice in chunk.get("choices") or []:
                    parts.append((choice.get("delta") or {}).get("content") or "")
                    finish = choice.get("finish_reason") or finish
        if finish is None:
            # a stream that ends without a finish reason was cut off (a gateway or proxy closed
            # it): what was received is a part of the answer and must never be taken for all of it
            raise GenerationError(
                "invalid_output",
                f"{self.label} stream ended without a finish reason after "
                f"{sum(map(len, parts))} characters (cut off).",
                provider=self.name, model=body.get("model"),
                input_tokens=(usage or {}).get("prompt_tokens"),
                output_tokens=(usage or {}).get("completion_tokens"),
                total_tokens=(usage or {}).get("total_tokens"), cost_usd=(usage or {}).get("cost"))
        return {"id": identifier, "model": reported_model, "usage": usage or {},
                "gateway_request_id": request_id,
                "choices": [{"message": {"content": "".join(parts)}, "finish_reason": finish}]}

    @staticmethod
    def _media_part(url: str) -> dict:
        if url.startswith("data:audio/"):
            header, data = url.split(",", 1)
            return {"type": "input_audio", "input_audio": {"data": data, "format": header[len("data:audio/"):].split(";")[0].replace("mpeg", "mp3")}}
        return {"type": "image_url", "image_url": {"url": url}}

    async def _chat(self, model: str, system: str, user: str, gen,
                    images: list[str] | None = None, prefix: str | None = None,
                    cache_key: str | None = None):
        content: Any = user
        if images:
            if ai_config.capabilities_of(model).instructions_in_user_with_images:
                user = f"{system}\n\nINPUT:\n{user}"
            # OpenAI-compatible multimodal message: text + image parts
            # (data: URLs or https URLs); a data:audio/ URL becomes an input_audio part.
            if any(u.startswith("data:audio/") for u in images) and not ai_config.capabilities_of(model).audio_input:
                raise GenerationError("invalid_request", f"model {model} is not declared to take audio input (config/models.json)")
            content = [{"type": "text", "text": user}] + [self._media_part(url) for url in images]
        body: dict[str, Any] = {
            "model": model,
            "temperature": gen.temperature,
            **({"max_tokens": gen.max_tokens} if gen.max_tokens is not None else {}),
            "messages": [
                self._system_message(model, system, prefix),
                {"role": "user", "content": content},
            ],
            **self._request_options(model, gen, cache_key),
            **self.extra_body,
        }
        if gen.seed is not None:
            body["seed"] = gen.seed
        streaming = ai_config.capabilities_of(model).streaming
        if streaming:
            body["stream"] = True
            body["stream_options"] = {"include_usage": True}
        try:
            # Non-streaming: the provider may hold the connection with no bytes until the
            # whole completion is ready, so httpx's `read` timeout is then a ceiling on the
            # total call. A model that streams resets it with every chunk: a true inactivity
            # timeout, which long, high-effort generations need.
            timeout = httpx.Timeout(
                connect=30.0,
                read=self.inactivity_timeout_s or ai_config.generation_provider().inactivity_timeout_s,
                write=30.0,
                pool=30.0,
            )
            async with httpx.AsyncClient(timeout=timeout) as client:
                if streaming:
                    data = await self._post_stream(client, body)
                else:
                    r = await client.post(
                        f"{self.base_url}{self.chat_path}",
                        headers=self._headers(),
                        json=body,
                    )
                    r.raise_for_status()
                    try:
                        data = r.json()
                    except ValueError as e:          # an empty or non-JSON body with a 200: the gateway's upstream failed; retried like a 5xx
                        raise GenerationError("provider_error", f"{self.label} answered with a body that is not JSON (HTTP {r.status_code}, {len(r.content)} bytes).") from e
                    data["gateway_request_id"] = r.headers.get(GATEWAY_REQUEST_ID_HEADER)
        except httpx.HTTPStatusError as e:
            raise self._map_http_error(e) from e
        except httpx.TimeoutException as e:
            raise GenerationError(
                "timeout", f"{self.label} request timed out."
            ) from e
        except httpx.HTTPError as e:
            raise GenerationError(
                "unreachable", f"Cannot reach {self.label}: {type(e).__name__}"
            ) from e
        # Extracted before the validity checks below: a response that gets
        # rejected for an empty/truncated completion was still a real,
        # billed call — its usage must be attached to any GenerationError
        # raised from here, or the cost is lost rather than booked.
        usage = data.get("usage") or {}
        cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
        reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
        billed: dict[str, Any] = {
            "provider": self.name,
            "model": model,
            "input_tokens": usage.get("prompt_tokens"),
            "output_tokens": usage.get("completion_tokens"),
            "total_tokens": usage.get("total_tokens"),
            "cost_usd": usage.get("cost"),
            "cached_tokens": cached,
            "reasoning_tokens": reasoning,
        }
        choice = (data.get("choices") or [{}])[0]
        content = choice.get("message", {}).get("content")
        if not isinstance(content, str) or not content.strip():
            raise GenerationError(
                "invalid_output", f"{self.label} returned an empty completion.",
                **billed,
            )
        if choice.get("finish_reason") in ("length", "max_tokens"):
            raise GenerationError(
                "invalid_output",
                f"{self.label} completion truncated at max_tokens for "
                f"model {model}.",
                **billed,
            )
        meta = {
            "input_tokens": usage.get("prompt_tokens"),
            "output_tokens": usage.get("completion_tokens"),
            "total_tokens": usage.get("total_tokens"),
            "cost_usd": usage.get("cost"),
            "generation_id": data.get("id"),
            "cached_tokens": cached,
            "cache_write_tokens": cache_write_tokens(usage),
            "prefix_sha256": hashlib.sha256((prefix or system).encode("utf-8")).hexdigest(),
            "gateway_request_id": data.get("gateway_request_id"),
            "usage_source": usage.get("usage_source"),
            "reasoning_tokens": reasoning,
            "reasoning_effort": body.get("reasoning_effort"),
        }
        reported_model = data.get("model")
        if reported_model and reported_model != model:
            # The resolved model we requested is the one config/parameters/
            # pricing.json has a price for; trust it for billing even when
            # the gateway echoes a different string back (e.g. a dated or
            # internally-aliased model id), and say so loudly rather than
            # silently mis-pricing the call.
            log.warning(
                "%s gateway echoed model=%s for requested model=%s; "
                "billing against the requested model.",
                self.label, reported_model, model,
            )
        return content, model, meta

    async def generate_text(
        self, role: str, system: str, user: str, images: list[str] | None = None,
        *, prefix: str | None = None, cache_key: str | None = None,
    ) -> GenerationResult:
        gen = ai_config.generation_for(role)
        attempted = ai_config.model_for(role)
        candidates = [self.model_map.get(m, m) for m in [attempted] + ai_config.fallback_models_for(role)]
        attempted = candidates[0]
        last_error: GenerationError | None = None
        # Usage already billed by a discarded attempt (a same-model retry or
        # an earlier fallback candidate that failed AFTER the provider
        # responded, e.g. truncated output) is real spend that must still
        # reach the eventual result — whether this call ultimately succeeds
        # on a later attempt or exhausts every candidate. provider/model are
        # tracked alongside the usage because a later, unbilled failure
        # (e.g. a timeout with no response at all) would otherwise overwrite
        # them with None on the error that ultimately gets raised.
        discarded_provider: str | None = None
        discarded_model: str | None = None
        discarded_input: int | None = None
        discarded_output: int | None = None
        discarded_total: int | None = None
        discarded_cost: float | None = None
        discarded_cached: int | None = None
        discarded_reasoning: int | None = None
        retry = ai_config.limits_settings().generation
        for model in candidates:
            # Provider hiccups (empty body, truncation, transport errors)
            # deserve one retry on the same model before giving up or
            # falling back — they are not model-quality failures. A gateway
            # that refuses the call for a moment (404 model unavailable, a
            # server error, a rate limit, a timeout) is asked again after a
            # pause (limits.generation) before the call falls back or fails.
            attempts, transient = 0, 0
            while attempts < 2:
                attempts += 1
                _attempt = attempts - 1
                try:
                    # Process-wide limit on parallel model calls (agents
                    # run in parallel inside and across documentaries).
                    async with slot("vision" if images else "llm"):
                        extra: dict[str, Any] = {k: v for k, v in (("images", images), ("prefix", prefix),
                                                   ("cache_key", cache_key)) if v}
                        text, used, meta = await self._chat(model, system, user, gen, **extra)
                    fallback_used = model != attempted
                    if fallback_used:
                        log.warning(
                            "%s model fallback for role=%s: %s -> %s "
                            "(reason: %s)",
                            self.label, role, attempted, model,
                            last_error.kind if last_error else "unknown",
                        )
                    return GenerationResult(
                        text=text,
                        model=used,
                        provider=self.name,
                        fallback_used=fallback_used,
                        input_tokens=_sum_optional(discarded_input, meta.get("input_tokens")),
                        output_tokens=_sum_optional(discarded_output, meta.get("output_tokens")),
                        total_tokens=_sum_optional(discarded_total, meta.get("total_tokens")),
                        cost_usd=_sum_optional(discarded_cost, meta.get("cost_usd")),
                        generation_id=meta.get("generation_id"),
                        cached_tokens=_sum_optional(discarded_cached, meta.get("cached_tokens")),
                        cache_write_tokens=meta.get("cache_write_tokens"),
                        prefix_sha256=meta.get("prefix_sha256"),
                        gateway_request_id=meta.get("gateway_request_id"),
                        usage_source=meta.get("usage_source"),
                        reasoning_tokens=_sum_optional(
                            discarded_reasoning, meta.get("reasoning_tokens")),
                        reasoning_effort=meta.get("reasoning_effort"),
                    )
                except GenerationError as e:
                    last_error = e
                    if e.kind == "rate_limited" or (e.kind == "provider_error" and "cpu overloaded" in str(e).lower()):
                        report_throttle("vision" if images else "llm")      # the provider says "too many": its limit shrinks for a while
                    if e.provider is not None:
                        discarded_provider, discarded_model = e.provider, e.model
                    discarded_input = _sum_optional(discarded_input, e.input_tokens)
                    discarded_output = _sum_optional(discarded_output, e.output_tokens)
                    discarded_total = _sum_optional(discarded_total, e.total_tokens)
                    discarded_cost = _sum_optional(discarded_cost, e.cost_usd)
                    discarded_cached = _sum_optional(discarded_cached, e.cached_tokens)
                    discarded_reasoning = _sum_optional(discarded_reasoning, e.reasoning_tokens)
                    # APIMaster can return a transient 503 while its CPU is above the
                    # gateway threshold.  Retrying/falling back immediately only adds
                    # another concurrent expensive request and makes the overload worse.
                    # A short bounded pause lets the gateway shed work without delaying
                    # ordinary provider errors or changing the retry policy for them.
                    if e.kind == "provider_error" and "cpu overloaded" in str(e).lower():
                        await asyncio.sleep(2.0 if _attempt == 0 else 4.0)
                    if e.kind in _FALLABLE_KINDS and transient < retry.transient_retries:
                        pauses = retry.transient_backoff_seconds or [0.0]
                        log.warning("%s %s for role=%s (try %s of %s): asking again after %ss", self.label, e.kind, role,
                                    transient + 1, retry.transient_retries, pauses[min(transient, len(pauses) - 1)])
                        await asyncio.sleep(pauses[min(transient, len(pauses) - 1)])
                        transient += 1
                        attempts -= 1                       # a pause-and-ask-again is not one of the hiccup attempts
                        continue
                    can_fallback = e.kind in _FALLABLE_KINDS or _content_risk_fallback(e)
                    if e.kind not in _FALLABLE_KINDS | {
                        "invalid_output", "unreachable"
                    } and not _content_risk_fallback(e):
                        e.provider, e.model = discarded_provider, discarded_model
                        e.input_tokens = discarded_input
                        e.output_tokens = discarded_output
                        e.total_tokens = discarded_total
                        e.cost_usd = discarded_cost
                        e.cached_tokens = discarded_cached
                        e.reasoning_tokens = discarded_reasoning
                        raise
                    if can_fallback:
                        break  # straight to the fallback candidate
        if last_error is not None:
            last_error.provider, last_error.model = discarded_provider, discarded_model
            last_error.input_tokens = discarded_input
            last_error.output_tokens = discarded_output
            last_error.total_tokens = discarded_total
            last_error.cost_usd = discarded_cost
            last_error.cached_tokens = discarded_cached
            last_error.reasoning_tokens = discarded_reasoning
            raise last_error
        raise GenerationError(
            "provider_error",
            f"All configured models failed for role {role}.",
        )

    @staticmethod
    def _extract_json(text: str) -> dict[str, Any]:
        """Parse JSON from model output, tolerating markdown fences and
        preamble/suffix prose around the object."""
        cleaned = text.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            pass
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start != -1 and end > start:
            try:
                return json.loads(cleaned[start : end + 1])
            except json.JSONDecodeError:
                pass
        repaired = json_repair.repair(cleaned)
        if repaired is not None:
            return repaired
        raise json.JSONDecodeError("no JSON object found", cleaned, 0)

    async def generate_structured(
        self, role: str, system: str, user: str, images: list[str] | None = None,
        *, prefix: str | None = None, cache_key: str | None = None,
    ) -> tuple[dict[str, Any], GenerationResult]:
        first = await self.generate_text(role, system, user, images,
                                         prefix=prefix, cache_key=cache_key)
        try:
            return self._extract_json(first.text), first
        except json.JSONDecodeError:
            pass
        # One strict-JSON repair attempt (Part 16) — non-JSON output is
        # a transient hiccup, not a stage failure; malformed output is
        # never silently accepted.
        log.warning(
            "%s non-JSON output for role=%s (%s chars, starts %r, ends %r); retrying with strict JSON",
            self.label, role, len(first.text), first.text[:80], first.text[-120:],
        )
        strict = (
            system
            + "\n\nCRITICAL: return ONLY one valid JSON object — no prose, "
              "no markdown fences, no trailing text."
        )
        repaired = await self.generate_text(role, strict, user, images,
                                            prefix=prefix, cache_key=cache_key)
        try:
            return self._extract_json(repaired.text), repaired
        except json.JSONDecodeError as e:
            log.error(
                "%s invalid JSON output for role=%s model=%s: %.200s",
                self.label, role, repaired.model, repaired.text,
            )
            # Both the first and the repair call were real, billed
            # generations (only their JSON parsing failed) — book the sum
            # of both rather than losing either.
            raise GenerationError(
                "invalid_output",
                f"Model {repaired.model} returned non-JSON output for "
                f"role {role} after one repair attempt.",
                provider=repaired.provider, model=repaired.model,
                input_tokens=_sum_optional(first.input_tokens, repaired.input_tokens),
                output_tokens=_sum_optional(first.output_tokens, repaired.output_tokens),
                total_tokens=_sum_optional(first.total_tokens, repaired.total_tokens),
                cost_usd=_sum_optional(first.cost_usd, repaired.cost_usd),
                cached_tokens=_sum_optional(first.cached_tokens, repaired.cached_tokens),
                reasoning_tokens=_sum_optional(first.reasoning_tokens, repaired.reasoning_tokens),
            ) from e
