"""Vendor adapters: Gemini (default), Anthropic Claude, OpenAI, Ollama (local) and record/replay.

Each adapter asks for JSON that matches the request schema, using the vendor's native structured-output
feature where one exists. The router validates the result regardless — native structured output is a
convenience, not a trust boundary.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx

from aegis.core.config import Settings
from aegis.core.hashing import sha256_of
from aegis.llm.base import Completion, LLMRequest, ProviderUnavailable


def _json_instruction(schema: dict[str, Any]) -> str:
    return (
        "\n\nRespond with a single JSON object and nothing else. It must validate against this JSON Schema:\n"
        + json.dumps(schema, separators=(",", ":"))
    )


def request_key(req: LLMRequest[Any], json_schema: dict[str, Any]) -> str:
    """Provider-independent hash of a request: used for replay fixtures and the llm_calls audit."""
    return sha256_of({"agent": req.agent, "system": req.system, "user": req.user, "schema": json_schema})


class GeminiProvider:
    name = "gemini"

    def __init__(self, settings: Settings) -> None:
        key = settings.gemini_api_key
        if key is None or not key.get_secret_value():
            raise ProviderUnavailable("AEGIS_GEMINI_API_KEY is not set")
        from google import genai

        self._client = genai.Client(api_key=key.get_secret_value())
        self._timeout = settings.llm_timeout_s
        self._temperature = settings.llm_temperature
        self._attempts = settings.llm_http_attempts

    async def complete(self, req: LLMRequest[Any], model: str, json_schema: dict[str, Any]) -> Completion:
        from google.genai import errors, types

        config = types.GenerateContentConfig(
            system_instruction=req.system,
            temperature=self._temperature,
            max_output_tokens=req.max_output_tokens,
            response_mime_type="application/json",
            response_json_schema=json_schema,
            # The timeout applies per attempt. Only transient statuses are retried, with capped exponential
            # backoff; anything else (bad key, bad request) fails at once and the router falls back.
            http_options=types.HttpOptions(
                timeout=int(self._timeout * 1000),
                retry_options=types.HttpRetryOptions(
                    attempts=self._attempts,
                    initial_delay=1.0,
                    max_delay=8.0,
                    http_status_codes=[408, 429, 500, 502, 503, 504],
                ),
            ),
        )
        try:
            resp = await self._client.aio.models.generate_content(
                model=model, contents=req.user, config=config
            )
        except errors.APIError as e:
            raise ProviderUnavailable(f"Gemini API error {getattr(e, 'code', '')}: {e}") from e
        except (httpx.HTTPError, TimeoutError) as e:
            raise ProviderUnavailable(f"Gemini unreachable: {type(e).__name__}") from e
        usage = resp.usage_metadata
        return Completion(
            text=resp.text or "",
            tokens_in=int(getattr(usage, "prompt_token_count", 0) or 0),
            tokens_out=int(getattr(usage, "candidates_token_count", 0) or 0),
            model=model,
        )


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, settings: Settings) -> None:
        key = settings.anthropic_api_key
        if key is None or not key.get_secret_value():
            raise ProviderUnavailable("AEGIS_ANTHROPIC_API_KEY is not set")
        import anthropic

        self._client = anthropic.AsyncAnthropic(
            api_key=key.get_secret_value(), timeout=settings.llm_timeout_s
        )

    async def complete(self, req: LLMRequest[Any], model: str, json_schema: dict[str, Any]) -> Completion:
        # Current Claude models reject non-default sampling parameters, so no temperature is sent. Native
        # structured output (output_config.format) supports only a subset of JSON Schema, while our Pydantic
        # schemas carry length/range constraints, so the schema goes in the prompt and the router validates.
        import anthropic

        try:
            resp = await self._client.messages.create(
                model=model,
                max_tokens=req.max_output_tokens,
                system=req.system + _json_instruction(json_schema),
                messages=[{"role": "user", "content": req.user}],
            )
        except anthropic.APIError as e:
            raise ProviderUnavailable(f"Anthropic API error: {type(e).__name__}") from e
        if resp.stop_reason == "refusal":
            raise ProviderUnavailable("Anthropic declined the request (stop_reason=refusal)")
        text = "".join(b.text for b in resp.content if b.type == "text")
        return Completion(text, resp.usage.input_tokens, resp.usage.output_tokens, model)


class OpenAIProvider:
    name = "openai"

    def __init__(self, settings: Settings) -> None:
        key = settings.openai_api_key
        if key is None or not key.get_secret_value():
            raise ProviderUnavailable("AEGIS_OPENAI_API_KEY is not set")
        import openai

        self._client = openai.AsyncOpenAI(api_key=key.get_secret_value(), timeout=settings.llm_timeout_s)
        self._temperature = settings.llm_temperature

    async def complete(self, req: LLMRequest[Any], model: str, json_schema: dict[str, Any]) -> Completion:
        import openai

        try:
            resp = await self._client.chat.completions.create(
                model=model,
                temperature=self._temperature,
                max_completion_tokens=req.max_output_tokens,
                messages=[
                    {"role": "system", "content": req.system},
                    {"role": "user", "content": req.user},
                ],
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": req.schema.__name__, "schema": json_schema, "strict": False},
                },
            )
        except openai.OpenAIError as e:
            raise ProviderUnavailable(f"OpenAI API error: {e}") from e
        u = resp.usage
        return Completion(
            resp.choices[0].message.content or "",
            u.prompt_tokens if u else 0,
            u.completion_tokens if u else 0,
            model,
        )


class OllamaProvider:
    """Local models through Ollama's chat API with JSON-schema constrained output."""

    name = "ollama"

    def __init__(self, settings: Settings) -> None:
        self._url = settings.ollama_url.rstrip("/")
        self._timeout = settings.llm_timeout_s
        self._temperature = settings.llm_temperature

    async def complete(self, req: LLMRequest[Any], model: str, json_schema: dict[str, Any]) -> Completion:
        body = {
            "model": model,
            "stream": False,
            "format": json_schema,
            "options": {"temperature": self._temperature, "num_predict": req.max_output_tokens},
            "messages": [
                {"role": "system", "content": req.system + _json_instruction(json_schema)},
                {"role": "user", "content": req.user},
            ],
        }
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as c:
                r = await c.post(f"{self._url}/api/chat", json=body)
                r.raise_for_status()
        except httpx.HTTPError as e:
            raise ProviderUnavailable(f"Ollama unreachable at {self._url}: {type(e).__name__}") from e
        data = r.json()
        return Completion(
            data.get("message", {}).get("content", ""),
            int(data.get("prompt_eval_count", 0)),
            int(data.get("eval_count", 0)),
            model,
        )


class ReplayProvider:
    """Serves recorded completions keyed by request hash; a miss is an error, never a guess."""

    name = "replay"

    def __init__(self, settings: Settings) -> None:
        self._dir = Path(settings.llm_replay_dir)

    async def complete(self, req: LLMRequest[Any], model: str, json_schema: dict[str, Any]) -> Completion:
        path = self._dir / f"{request_key(req, json_schema)}.json"
        if not path.exists():
            raise ProviderUnavailable(f"no recording for {req.agent} request {path.stem[:12]}")
        rec = json.loads(path.read_text(encoding="utf-8"))
        return Completion(
            rec["text"], rec.get("tokens_in", 0), rec.get("tokens_out", 0), rec.get("model", model)
        )


def record(
    settings: Settings, req: LLMRequest[Any], json_schema: dict[str, Any], c: Completion, provider: str
) -> None:
    d = Path(settings.llm_replay_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{request_key(req, json_schema)}.json").write_text(
        json.dumps(
            {
                "agent": req.agent,
                "provider": provider,
                "model": c.model,
                "text": c.text,
                "tokens_in": c.tokens_in,
                "tokens_out": c.tokens_out,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
