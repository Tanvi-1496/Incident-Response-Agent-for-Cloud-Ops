"""Provider-agnostic LLM layer. Agents use :class:`LLMRouter` with an :class:`LLMRequest`."""

from aegis.llm.base import BudgetExceeded, LLMRequest, LLMResult, ProviderUnavailable
from aegis.llm.router import LLMRouter, UsageSink, extract_json, models_for

__all__ = [
    "BudgetExceeded",
    "LLMRequest",
    "LLMResult",
    "LLMRouter",
    "ProviderUnavailable",
    "UsageSink",
    "extract_json",
    "models_for",
]
