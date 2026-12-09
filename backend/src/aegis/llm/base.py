"""Provider-agnostic LLM interface.

Agents never talk to a vendor SDK. They build an ``LLMRequest`` (system prompt, untrusted context already
spotlighted, the Pydantic output schema, a model tier and a deterministic ``heuristic`` fallback) and the
router decides which provider serves it, validates the output, retries once with the validation error, falls
back along the configured chain and records usage.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from pydantic import BaseModel

Tier = Literal["fast", "strong"]


@dataclass
class LLMRequest[T: BaseModel]:
    agent: str
    system: str
    user: str
    schema: type[T]
    tier: Tier = "fast"
    max_output_tokens: int = 4096
    # Deterministic offline reasoner for this request. Required: AEGIS must work without any LLM.
    heuristic: Callable[[], T] | None = None
    incident_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class Completion:
    text: str
    tokens_in: int
    tokens_out: int
    model: str


@dataclass
class LLMResult[T: BaseModel]:
    value: T
    provider: str
    model: str
    tokens_in: int
    tokens_out: int
    latency_ms: int
    cost_usd: float
    prompt_hash: str
    fallback_from: str | None = None
    attempts: int = 1


class Provider(Protocol):
    name: str

    async def complete(self, req: LLMRequest[Any], model: str, json_schema: dict[str, Any]) -> Completion: ...


class ProviderUnavailable(Exception):
    """The provider cannot serve requests (missing key, network down, rate limited, timed out)."""


class BudgetExceeded(Exception):
    """The incident's token budget would be exceeded; the caller must degrade gracefully."""
