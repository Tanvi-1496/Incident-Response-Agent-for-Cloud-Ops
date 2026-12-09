"""LLM router: provider selection, structured-output validation, repair retry, fallback, budgets, usage.

Flow for one request:
  1. Check the incident's token budget (Budget Governor).
  2. Try providers in order: configured primary, then the fallback chain.
     * ``heuristic`` calls the request's deterministic reasoner (no network, no tokens).
     * Others return text that must parse as JSON and validate against the request schema.
     * On a validation error, retry once with the error appended (a "repair" turn).
  3. Record an ``llm_calls`` row and an OpenTelemetry GenAI span, publish usage for the UI.

Costs: AEGIS does not hard-code vendor prices (they change). Set AEGIS_LLM_PRICE_IN_PER_MTOK /
AEGIS_LLM_PRICE_OUT_PER_MTOK to have token usage converted into an estimate; otherwise cost is 0 and the UI
shows tokens only.
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any

from pydantic import BaseModel, ValidationError

from aegis.core.config import LLMProviderName, Settings, get_settings
from aegis.core.logging import get_logger
from aegis.core.otel import tracer
from aegis.llm.base import BudgetExceeded, LLMRequest, LLMResult, Provider, ProviderUnavailable
from aegis.llm.providers import (
    AnthropicProvider,
    GeminiProvider,
    OllamaProvider,
    OpenAIProvider,
    ReplayProvider,
    record,
    request_key,
)

log = get_logger(__name__)

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.S)


def extract_json(text: str) -> Any:
    """Parse JSON from a model reply, tolerating code fences and leading prose."""
    t = _FENCE.sub("", text.strip())
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        start, end = t.find("{"), t.rfind("}")
        if start != -1 and end > start:
            return json.loads(t[start : end + 1])
        raise


# Default model per provider and tier. AEGIS_LLM_MODEL_FAST/STRONG override the *primary* provider only;
# AEGIS_<PROVIDER>_MODEL_FAST/STRONG override any provider. Model IDs change often: keep them configurable.
_DEFAULT_MODELS: dict[str, tuple[str, str]] = {
    "gemini": ("gemini-3.8-flash", "gemini-pro-latest"),
    "anthropic": ("claude-haiku-5-5", "claude-sonnet-5-5"),
    "openai": ("gpt-5-mini", "gpt-5"),
    "ollama": ("qwen2.5:7b-instruct", "qwen2.5:14b-instruct"),
    "replay": ("replay", "replay"),
}


def models_for(provider: str, s: Settings) -> dict[str, str]:
    fast, strong = _DEFAULT_MODELS.get(provider, ("unknown", "unknown"))
    if provider == s.llm_provider.value:
        fast, strong = s.llm_model_fast, s.llm_model_strong
    return {
        "fast": os.environ.get(f"AEGIS_{provider.upper()}_MODEL_FAST") or fast,
        "strong": os.environ.get(f"AEGIS_{provider.upper()}_MODEL_STRONG") or strong,
    }


def _cost(tokens_in: int, tokens_out: int) -> float:
    pin = float(os.environ.get("AEGIS_LLM_PRICE_IN_PER_MTOK", "0") or 0)
    pout = float(os.environ.get("AEGIS_LLM_PRICE_OUT_PER_MTOK", "0") or 0)
    return round(tokens_in / 1e6 * pin + tokens_out / 1e6 * pout, 6)


class UsageSink:
    """Where the router reports usage. The orchestrator supplies one that writes llm_calls rows."""

    async def record(
        self,
        req: LLMRequest[Any],
        result: LLMResult[Any] | None,
        error: str | None,
        provider: str,
        model: str,
        latency_ms: int,
    ) -> None:
        return None

    async def remaining_budget(self, req: LLMRequest[Any]) -> int | None:
        return None


# Provider clients are shared by every router in the process (one per settings object), so an unconfigured
# provider is discovered, and logged, once rather than on every request.
# Keyed by id(settings), so each entry also keeps its Settings object: that keeps the id from being reused by
# another Settings while the entry exists, and the identity check below rejects any stale entry.
_PROVIDER_CACHE: dict[tuple[int, str], tuple[Settings, Provider | None]] = {}


class LLMRouter:
    def __init__(self, settings: Settings | None = None, sink: UsageSink | None = None) -> None:
        self.s = settings or get_settings()
        self.sink = sink or UsageSink()
        self._providers: dict[str, Provider | None] = {}

    def chain(self) -> list[str]:
        out: list[str] = []
        for p in [self.s.llm_provider, *self.s.llm_fallback, LLMProviderName.HEURISTIC]:
            if p.value not in out:
                out.append(p.value)
        return out

    def effective_provider(self) -> str:
        """The provider that will actually answer: the first in the chain that is configured (key set, client
        created). No network call, so a configured but unreachable provider still counts until a call fails."""
        for name in self.chain():
            if name == "heuristic":
                return name
            try:
                self._provider(name)
                return name
            except ProviderUnavailable:
                continue
        return "heuristic"

    def _provider(self, name: str) -> Provider:
        cache_key = (id(self.s), name)
        cached = _PROVIDER_CACHE.get(cache_key)
        if name not in self._providers and cached is not None and cached[0] is self.s:
            self._providers[name] = cached[1]
        if name not in self._providers:
            factories: dict[str, Any] = {
                "gemini": GeminiProvider,
                "anthropic": AnthropicProvider,
                "openai": OpenAIProvider,
                "ollama": OllamaProvider,
                "replay": ReplayProvider,
            }
            try:
                self._providers[name] = factories[name](self.s)
            except ProviderUnavailable as e:
                log.warning("llm.provider_unavailable", provider=name, reason=str(e))
                self._providers[name] = None
            _PROVIDER_CACHE[cache_key] = (self.s, self._providers[name])
        p = self._providers[name]
        if p is None:
            raise ProviderUnavailable(f"provider {name} is not configured")
        return p

    async def run[T: BaseModel](self, req: LLMRequest[T]) -> LLMResult[T]:
        schema = req.schema.model_json_schema()
        key = request_key(req, schema)
        remaining = await self.sink.remaining_budget(req)
        errors: list[str] = []
        first = self.chain()[0]

        for name in self.chain():
            if name == "heuristic":
                if req.heuristic is None:
                    errors.append("heuristic: no offline reasoner for this request")
                    continue
                t0 = time.perf_counter()
                value = req.heuristic()
                result = LLMResult(
                    value=value,
                    provider="heuristic",
                    model="aegis-offline-reasoner",
                    tokens_in=0,
                    tokens_out=0,
                    latency_ms=int((time.perf_counter() - t0) * 1000),
                    cost_usd=0.0,
                    prompt_hash=key,
                    fallback_from=first if first != "heuristic" else None,
                )
                await self.sink.record(req, result, None, "heuristic", result.model, result.latency_ms)
                return result

            if remaining is not None and remaining <= 0:
                # Budget Governor: no more paid calls for this incident; only the offline reasoner may run.
                errors.append(f"{name}: token budget exhausted")
                if req.heuristic is None:
                    raise BudgetExceeded("; ".join(errors))
                continue
            model = models_for(name, self.s)[req.tier]
            try:
                provider = self._provider(name)
            except ProviderUnavailable as e:
                errors.append(str(e))
                continue

            attempt_req = req
            for attempt in (1, 2):
                t0 = time.perf_counter()
                with tracer("aegis.llm").start_as_current_span(f"chat {model}") as span:
                    span.set_attribute("gen_ai.system", name)
                    span.set_attribute("gen_ai.operation.name", "chat")
                    span.set_attribute("gen_ai.request.model", model)
                    span.set_attribute("aegis.agent", req.agent)
                    try:
                        comp = await provider.complete(attempt_req, model, schema)
                    except ProviderUnavailable as e:
                        ms = int((time.perf_counter() - t0) * 1000)
                        await self.sink.record(req, None, str(e), name, model, ms)
                        errors.append(f"{name}: {e}")
                        span.set_attribute("error.type", "provider_unavailable")
                        break
                    span.set_attribute("gen_ai.usage.input_tokens", comp.tokens_in)
                    span.set_attribute("gen_ai.usage.output_tokens", comp.tokens_out)
                ms = int((time.perf_counter() - t0) * 1000)
                try:
                    value = req.schema.model_validate(extract_json(comp.text))
                except (json.JSONDecodeError, ValidationError) as e:
                    msg = str(e)[:1500]
                    await self.sink.record(req, None, f"invalid output: {msg[:300]}", name, comp.model, ms)
                    errors.append(f"{name}: invalid output (attempt {attempt})")
                    attempt_req = LLMRequest(
                        agent=req.agent,
                        system=req.system,
                        schema=req.schema,
                        tier=req.tier,
                        max_output_tokens=req.max_output_tokens,
                        heuristic=req.heuristic,
                        incident_id=req.incident_id,
                        metadata=req.metadata,
                        user=req.user
                        + "\n\nYour previous reply was rejected by the validator:\n"
                        + msg
                        + "\nReturn corrected JSON only.",
                    )
                    continue
                if self.s.llm_record and name != "replay":
                    record(self.s, req, schema, comp, name)
                result = LLMResult(
                    value=value,
                    provider=name,
                    model=comp.model,
                    tokens_in=comp.tokens_in,
                    tokens_out=comp.tokens_out,
                    latency_ms=ms,
                    cost_usd=_cost(comp.tokens_in, comp.tokens_out),
                    prompt_hash=key,
                    fallback_from=first if name != first else None,
                    attempts=attempt,
                )
                await self.sink.record(req, result, None, name, comp.model, ms)
                return result

        raise ProviderUnavailable("all LLM providers failed: " + " | ".join(errors))
