"""Database-backed usage sink: one ``llm_calls`` row per attempt, incident token totals, Budget Governor."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select, update

from aegis.core.config import Settings, get_settings
from aegis.core.logging import get_logger
from aegis.db.models import Incident, LLMCall
from aegis.db.session import session_scope
from aegis.events.bus import publish
from aegis.llm.base import LLMRequest, LLMResult
from aegis.llm.router import UsageSink

log = get_logger(__name__)


class DbUsageSink(UsageSink):
    def __init__(self, settings: Settings | None = None, agent_run_id: uuid.UUID | None = None) -> None:
        self.s = settings or get_settings()
        self.agent_run_id = agent_run_id

    async def remaining_budget(self, req: LLMRequest[Any]) -> int | None:
        if not req.incident_id:
            return None
        async with session_scope() as db:
            row = (
                await db.execute(
                    select(Incident.tokens_used, Incident.severity).where(
                        Incident.id == uuid.UUID(req.incident_id)
                    )
                )
            ).first()
        if row is None:
            return None
        return self.s.budget_for(row.severity) - int(row.tokens_used or 0)

    async def record(
        self,
        req: LLMRequest[Any],
        result: LLMResult[Any] | None,
        error: str | None,
        provider: str,
        model: str,
        latency_ms: int,
    ) -> None:
        inc_id = uuid.UUID(req.incident_id) if req.incident_id else None
        tokens = (result.tokens_in + result.tokens_out) if result else 0
        cost = result.cost_usd if result else 0.0
        async with session_scope() as db:
            db.add(
                LLMCall(
                    agent_run_id=self.agent_run_id,
                    incident_id=inc_id,
                    agent=req.agent,
                    provider=provider,
                    model=model[:64],
                    prompt_hash=result.prompt_hash if result else "",
                    tokens_in=result.tokens_in if result else 0,
                    tokens_out=result.tokens_out if result else 0,
                    latency_ms=latency_ms,
                    cost_usd=cost,
                    ok=error is None,
                    error=error,
                    fallback_from=result.fallback_from if result else None,
                )
            )
            if inc_id and tokens:
                await db.execute(
                    update(Incident)
                    .where(Incident.id == inc_id)
                    .values(tokens_used=Incident.tokens_used + tokens, cost_usd=Incident.cost_usd + cost)
                )
        if inc_id:
            try:
                await publish(
                    "llm.usage",
                    {
                        "incident_id": str(inc_id),
                        "agent": req.agent,
                        "provider": provider,
                        "model": model,
                        "tokens": tokens,
                        "ok": error is None,
                        "fallback_from": result.fallback_from if result else None,
                    },
                )
            except Exception:  # usage events are best effort; the llm_calls row is the record
                log.warning("llm.usage_publish_failed", incident_id=str(inc_id))
