"""Bookkeeping for one agent step: agent_runs row, timeline event, SSE events, token totals."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select

from aegis.core.clock import utcnow
from aegis.core.logging import get_logger
from aegis.db.models import AgentRun, LLMCall
from aegis.db.session import session_scope
from aegis.events.bus import publish

log = get_logger(__name__)


@dataclass
class RunHandle:
    id: uuid.UUID
    incident_id: uuid.UUID
    agent: str
    summary: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


async def _publish(event: str, data: dict[str, Any]) -> None:
    try:
        await publish(event, data)
    except Exception:  # the UI stream is best effort; the database is the record
        log.warning("orchestration.publish_failed", ui_event=event)


@asynccontextmanager
async def agent_run(incident_id: str | uuid.UUID, agent: str, round_: int = 1) -> AsyncIterator[RunHandle]:
    inc = uuid.UUID(str(incident_id))
    async with session_scope() as db:
        run = AgentRun(incident_id=inc, agent=agent, status="running", round=round_)
        db.add(run)
        await db.flush()
        h = RunHandle(run.id, inc, agent)
    await _publish("agent.started", {"incident_id": str(inc), "agent": agent, "run_id": str(h.id)})
    status, error = "succeeded", None
    try:
        yield h
    except Exception as e:
        status, error = "failed", f"{type(e).__name__}: {e}"[:1000]
        raise
    finally:
        async with session_scope() as db:
            agg = (
                await db.execute(
                    select(
                        func.coalesce(func.sum(LLMCall.tokens_in), 0),
                        func.coalesce(func.sum(LLMCall.tokens_out), 0),
                        func.coalesce(func.sum(LLMCall.cost_usd), 0.0),
                        func.count(LLMCall.id),
                    ).where(LLMCall.agent_run_id == h.id)
                )
            ).one()
            last = (
                await db.execute(
                    select(LLMCall.provider, LLMCall.model)
                    .where(LLMCall.agent_run_id == h.id, LLMCall.ok)
                    .order_by(LLMCall.ts.desc())
                    .limit(1)
                )
            ).first()
            row = await db.get(AgentRun, h.id)
            assert row is not None
            run = row
            run.status, run.error, run.ended_at = status, error, utcnow()
            run.tokens_in, run.tokens_out, run.cost_usd = int(agg[0]), int(agg[1]), float(agg[2])
            run.retries = max(int(agg[3]) - 1, 0)
            if last:
                run.provider, run.model = last.provider, last.model
            run.output_summary = h.summary[:2000] or None
        await _publish(
            "agent.finished",
            {
                "incident_id": str(inc),
                "agent": agent,
                "run_id": str(h.id),
                "status": status,
                "summary": h.summary[:500],
                **h.extra,
            },
        )
