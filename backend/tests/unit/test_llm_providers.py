"""Vendor adapters against fake SDK clients (the SDKs use their own HTTP stacks, which respx cannot intercept)
and respx for the plain-httpx Ollama adapter. Proves request shape and parsing only: the unit suite never
reaches the network, and live calls need real keys."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import respx
from pydantic import BaseModel, SecretStr

from aegis.core.config import Settings
from aegis.llm import LLMRequest, ProviderUnavailable
from aegis.llm.providers import AnthropicProvider, GeminiProvider, OllamaProvider, OpenAIProvider


class Out(BaseModel):
    answer: str


REQ = LLMRequest(agent="t", system="be brief", user="hi", schema=Out)
SCHEMA = Out.model_json_schema()


def test_missing_keys_mean_unavailable() -> None:
    s = Settings()
    for cls in (GeminiProvider, AnthropicProvider, OpenAIProvider):
        with pytest.raises(ProviderUnavailable):
            cls(s)


class _FakeGeminiModels:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.kwargs: dict[str, Any] = {}

    async def generate_content(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        if self.error:
            raise self.error
        return SimpleNamespace(
            text='{"answer": "ok"}',
            usage_metadata=SimpleNamespace(prompt_token_count=12, candidates_token_count=3),
        )


def _gemini(fake: _FakeGeminiModels) -> GeminiProvider:
    p = GeminiProvider(Settings(gemini_api_key=SecretStr("test-key")))
    p._client = SimpleNamespace(aio=SimpleNamespace(models=fake))  # type: ignore[assignment]
    return p


async def test_gemini_requests_json_schema_and_reads_usage() -> None:
    fake = _FakeGeminiModels()
    c = await _gemini(fake).complete(REQ, "m-fast", SCHEMA)
    assert c.text == '{"answer": "ok"}' and (c.tokens_in, c.tokens_out) == (12, 3)
    cfg = fake.kwargs["config"]
    assert fake.kwargs["model"] == "m-fast"
    assert cfg.response_mime_type == "application/json" and cfg.response_json_schema == SCHEMA
    assert cfg.system_instruction == "be brief"


async def test_gemini_api_error_is_unavailable() -> None:
    from google.genai import errors

    fake = _FakeGeminiModels(errors.APIError(429, {"error": {"code": 429, "message": "quota"}}))
    with pytest.raises(ProviderUnavailable, match="Gemini API error"):
        await _gemini(fake).complete(REQ, "m-fast", SCHEMA)


class _FakeOpenAICompletions:
    def __init__(self) -> None:
        self.kwargs: dict[str, Any] = {}

    async def create(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content='{"answer": "ok"}'))],
            usage=SimpleNamespace(prompt_tokens=7, completion_tokens=2),
        )


async def test_openai_uses_json_schema_response_format() -> None:
    p = OpenAIProvider(Settings(openai_api_key=SecretStr("test-key")))
    fake = _FakeOpenAICompletions()
    p._client = SimpleNamespace(chat=SimpleNamespace(completions=fake))  # type: ignore[assignment]
    c = await p.complete(REQ, "m", SCHEMA)
    assert c.text == '{"answer": "ok"}' and c.tokens_in == 7
    rf = fake.kwargs["response_format"]
    assert rf["type"] == "json_schema" and rf["json_schema"]["name"] == "Out"


@respx.mock
async def test_ollama_constrains_format() -> None:
    route = respx.post("http://ollama.test:11434/api/chat").mock(
        return_value=httpx.Response(
            200, json={"message": {"content": '{"answer": "ok"}'}, "prompt_eval_count": 5, "eval_count": 4}
        )
    )
    c = await OllamaProvider(Settings(ollama_url="http://ollama.test:11434")).complete(REQ, "qwen", SCHEMA)
    assert c.tokens_out == 4
    assert json.loads(route.calls.last.request.content)["format"] == SCHEMA


@respx.mock
async def test_ollama_unreachable() -> None:
    respx.post("http://ollama.test:11434/api/chat").mock(side_effect=httpx.ConnectError("refused"))
    with pytest.raises(ProviderUnavailable, match="unreachable"):
        await OllamaProvider(Settings(ollama_url="http://ollama.test:11434")).complete(REQ, "qwen", SCHEMA)


class _FakeMessages:
    def __init__(self, stop_reason: str) -> None:
        self.stop_reason = stop_reason
        self.kwargs: dict[str, Any] = {}

    async def create(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        return SimpleNamespace(
            stop_reason=self.stop_reason,
            content=[SimpleNamespace(type="text", text='{"answer": "ok"}')],
            usage=SimpleNamespace(input_tokens=9, output_tokens=4),
        )


async def test_anthropic_sends_schema_in_system_and_no_temperature() -> None:
    p = AnthropicProvider(Settings(anthropic_api_key=SecretStr("test-key")))
    fake = _FakeMessages("end_turn")
    p._client = SimpleNamespace(messages=fake)  # type: ignore[assignment]
    c = await p.complete(REQ, "claude-haiku-5-5", SCHEMA)
    assert c.text == '{"answer": "ok"}' and c.tokens_in == 9
    assert "temperature" not in fake.kwargs and "JSON Schema" in fake.kwargs["system"]


async def test_anthropic_refusal_is_unavailable() -> None:
    p = AnthropicProvider(Settings(anthropic_api_key=SecretStr("test-key")))
    p._client = SimpleNamespace(messages=_FakeMessages("refusal"))  # type: ignore[assignment]
    with pytest.raises(ProviderUnavailable, match="refusal"):
        await p.complete(REQ, "claude-haiku-5-5", SCHEMA)
