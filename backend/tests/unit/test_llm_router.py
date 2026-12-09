"""LLM router: validation, repair retry, fallback, budget, determinism. No network."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import BaseModel, Field

from aegis.core.config import LLMProviderName, Settings
from aegis.llm import BudgetExceeded, LLMRequest, LLMRouter, ProviderUnavailable, UsageSink, extract_json
from aegis.llm.base import Completion
from aegis.llm.providers import ReplayProvider, record, request_key
from aegis.security.injection import spotlight


class Out(BaseModel):
    answer: str
    score: float = Field(ge=0, le=1)


class FakeProvider:
    def __init__(self, name: str, replies: list[str | Exception]) -> None:
        self.name = name
        self.replies = list(replies)
        self.calls: list[LLMRequest[Any]] = []

    async def complete(self, req: LLMRequest[Any], model: str, json_schema: dict[str, Any]) -> Completion:
        self.calls.append(req)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return Completion(r, 100, 20, model)


class RecordingSink(UsageSink):
    def __init__(self, remaining: int | None = None) -> None:
        self.rows: list[tuple[str, str | None]] = []
        self.remaining = remaining

    async def record(self, req, result, error, provider, model, latency_ms):  # type: ignore[no-untyped-def]
        self.rows.append((provider, error))

    async def remaining_budget(self, req):  # type: ignore[no-untyped-def]
        return self.remaining


def _settings(primary: str = "gemini", fallback: list[str] | None = None) -> Settings:
    return Settings(
        llm_provider=LLMProviderName(primary),
        llm_fallback=[LLMProviderName(f) for f in (fallback or ["heuristic"])],
    )


def _req(heuristic: bool = True) -> LLMRequest[Out]:
    return LLMRequest(
        agent="test",
        system="sys",
        user="question",
        schema=Out,
        heuristic=(lambda: Out(answer="offline", score=0.5)) if heuristic else None,
    )


def _router(providers: dict[str, Any], sink: UsageSink | None = None, **kw: Any) -> LLMRouter:
    r = LLMRouter(_settings(**kw), sink)
    r._providers.update(providers)
    return r


class TestExtractJson:
    def test_plain(self) -> None:
        assert extract_json('{"a": 1}') == {"a": 1}

    def test_fenced(self) -> None:
        assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}

    def test_with_prose(self) -> None:
        assert extract_json('Here you go: {"a": {"b": 2}} hope it helps') == {"a": {"b": 2}}


class TestRouter:
    async def test_valid_output_from_primary(self) -> None:
        p = FakeProvider("gemini", ['{"answer": "x", "score": 0.9}'])
        sink = RecordingSink()
        res = await _router({"gemini": p}, sink).run(_req())
        assert res.value.answer == "x" and res.provider == "gemini" and res.attempts == 1
        assert res.fallback_from is None and res.tokens_in == 100
        assert sink.rows == [("gemini", None)]

    async def test_repair_retry_includes_validator_error(self) -> None:
        p = FakeProvider("gemini", ['{"answer": "x", "score": 7}', '{"answer": "x", "score": 0.7}'])
        res = await _router({"gemini": p}).run(_req())
        assert res.attempts == 2 and res.value.score == 0.7
        assert "rejected by the validator" in p.calls[1].user

    async def test_falls_back_to_next_provider_then_heuristic(self) -> None:
        g = FakeProvider("gemini", [ProviderUnavailable("429")])
        o = FakeProvider("openai", ["not json", "still not json"])
        sink = RecordingSink()
        res = await _router({"gemini": g, "openai": o}, sink, fallback=["openai", "heuristic"]).run(_req())
        assert res.provider == "heuristic" and res.fallback_from == "gemini" and res.value.answer == "offline"
        assert [r[0] for r in sink.rows] == ["gemini", "openai", "openai", "heuristic"]
        assert sink.rows[-1][1] is None

    async def test_unconfigured_provider_falls_back(self) -> None:
        # No GEMINI key in the test environment: construction fails, router moves on.
        res = await LLMRouter(_settings()).run(_req())
        assert res.provider == "heuristic" and res.fallback_from == "gemini"
        assert res.model == "aegis-offline-reasoner" and res.cost_usd == 0

    async def test_all_fail_without_heuristic(self) -> None:
        g = FakeProvider("gemini", [ProviderUnavailable("down")])
        with pytest.raises(ProviderUnavailable, match="all LLM providers failed"):
            await _router({"gemini": g}).run(_req(heuristic=False))

    async def test_budget_exhausted_uses_offline_reasoner_only(self) -> None:
        g = FakeProvider("gemini", ['{"answer": "paid", "score": 1}'])
        res = await _router({"gemini": g}, RecordingSink(remaining=0)).run(_req())
        assert res.provider == "heuristic" and g.calls == []

    async def test_budget_exhausted_without_heuristic_raises(self) -> None:
        g = FakeProvider("gemini", ['{"answer": "paid", "score": 1}'])
        with pytest.raises(BudgetExceeded):
            await _router({"gemini": g}, RecordingSink(remaining=0)).run(_req(heuristic=False))

    def test_chain_deduplicates_and_ends_with_heuristic(self) -> None:
        r = LLMRouter(_settings("gemini", ["anthropic", "gemini"]))
        assert r.chain() == ["gemini", "anthropic", "heuristic"]


class TestReplay:
    async def test_record_then_replay(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        s = Settings(llm_replay_dir=str(tmp_path))
        req = _req()
        schema = Out.model_json_schema()
        record(
            s, req, schema, Completion('{"answer": "rec", "score": 0.4}', 10, 5, "gemini-3.8-flash"), "gemini"
        )
        comp = await ReplayProvider(s).complete(req, "replay", schema)
        assert comp.model == "gemini-3.8-flash" and '"rec"' in comp.text

    async def test_replay_miss_is_an_error(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        with pytest.raises(ProviderUnavailable, match="no recording"):
            await ReplayProvider(Settings(llm_replay_dir=str(tmp_path))).complete(
                _req(), "replay", Out.model_json_schema()
            )

    def test_request_key_is_stable_with_spotlighted_data(self) -> None:
        a = LLMRequest(agent="t", system="s", user=spotlight("logs", "boom"), schema=Out)
        b = LLMRequest(agent="t", system="s", user=spotlight("logs", "boom"), schema=Out)
        schema = Out.model_json_schema()
        assert request_key(a, schema) == request_key(b, schema)


def test_effective_provider_skips_providers_without_a_key() -> None:
    from pydantic import SecretStr

    assert LLMRouter(_settings("gemini")).effective_provider() == "heuristic"
    keyed = Settings(llm_provider=LLMProviderName("gemini"), gemini_api_key=SecretStr("k"))
    assert LLMRouter(keyed).effective_provider() == "gemini"
    assert LLMRouter(_settings("heuristic")).effective_provider() == "heuristic"
