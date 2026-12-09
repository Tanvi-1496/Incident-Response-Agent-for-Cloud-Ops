"""Operational analytics for the Command Center: every figure is computed from stored records.

A metric with no samples in the window is ``null`` (with ``n = 0``), never a made-up zero.
"""

from __future__ import annotations

import statistics
from collections import Counter
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aegis.api.deps import Principal, current_principal, db_session
from aegis.core.clock import utcnow
from aegis.db.models import ActionProposal, AgentRun, Hypothesis, Incident
from aegis.incidents.lifecycle import OPEN_STATES

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])


class Duration(BaseModel):
    """Median and 90th percentile in seconds over ``n`` samples; null when ``n`` is 0."""

    n: int
    median_s: float | None
    p90_s: float | None


class AgentStat(BaseModel):
    agent: str
    runs: int
    failed: int
    median_ms: float | None
    tokens: int
    cost_usd: float
    providers: dict[str, int]


class DayCount(BaseModel):
    day: str
    detected: int
    resolved: int


class Summary(BaseModel):
    window_days: int
    since: datetime
    generated_at: datetime
    open_total: int
    open_by_status: dict[str, int]
    open_by_severity: dict[str, int]
    detected: int
    resolved: int
    escalated: int
    by_mode: dict[str, int]
    by_fault_class: dict[str, int]
    mtta: Duration
    mttr: Duration
    time_to_detect: Duration
    root_cause_rate: float | None
    hypotheses: dict[str, int]
    actions_by_status: dict[str, int]
    verification: dict[str, int]
    agents: list[AgentStat]
    tokens: int
    cost_usd: float
    daily: list[DayCount]


def duration(values: list[float]) -> Duration:
    if not values:
        return Duration(n=0, median_s=None, p90_s=None)
    s = sorted(values)
    p90 = s[min(len(s) - 1, round(0.9 * (len(s) - 1)))]
    return Duration(n=len(s), median_s=round(statistics.median(s), 1), p90_s=round(p90, 1))


def _secs(a: datetime | None, b: datetime | None) -> float | None:
    return (b - a).total_seconds() if a and b and b >= a else None


@router.get("/summary", response_model=Summary, summary="Incident, remediation and agent analytics")
async def summary(
    days: int = Query(default=7, ge=1, le=90),
    session: AsyncSession = Depends(db_session),
    _: Principal = Depends(current_principal),
) -> Summary:
    now = utcnow()
    since = now - timedelta(days=days)

    open_rows = (
        await session.execute(
            select(Incident.status, Incident.severity).where(Incident.status.in_(OPEN_STATES))
        )
    ).all()
    incs = (await session.execute(select(Incident).where(Incident.detected_at >= since))).scalars().all()
    ids = [i.id for i in incs]
    acts = (
        (await session.execute(select(ActionProposal).where(ActionProposal.incident_id.in_(ids))))
        .scalars()
        .all()
        if ids
        else []
    )
    hyps = (
        (await session.execute(select(Hypothesis.status).where(Hypothesis.incident_id.in_(ids))))
        .scalars()
        .all()
        if ids
        else []
    )
    runs = (await session.execute(select(AgentRun).where(AgentRun.started_at >= since))).scalars().all()

    mtta = [s for i in incs if (s := _secs(i.detected_at, i.acknowledged_at)) is not None]
    mttr = [s for i in incs if (s := _secs(i.detected_at, i.resolved_at)) is not None]
    ttd = [s for i in incs if (s := _secs(i.fault_started_at, i.detected_at)) is not None]
    investigated = [i for i in incs if i.status not in ("detected", "triaged", "investigating", "suppressed")]

    verification: Counter[str] = Counter()
    for a in acts:
        outcome = ((a.result or {}).get("verification") or {}).get("outcome")
        if outcome:
            verification[outcome] += 1

    agents: dict[str, list[AgentRun]] = {}
    for r in runs:
        agents.setdefault(r.agent, []).append(r)
    agent_stats = []
    for name, rs in sorted(agents.items()):
        ms = [d * 1000 for r in rs if (d := _secs(r.started_at, r.ended_at)) is not None]
        agent_stats.append(
            AgentStat(
                agent=name,
                runs=len(rs),
                failed=sum(r.status == "failed" for r in rs),
                median_ms=round(statistics.median(ms), 1) if ms else None,
                tokens=sum(r.tokens_in + r.tokens_out for r in rs),
                cost_usd=round(sum(r.cost_usd for r in rs), 6),
                providers=dict(Counter(r.provider or "none" for r in rs)),
            )
        )

    daily: dict[str, list[int]] = {}
    for d in range(days - 1, -1, -1):
        daily[(now - timedelta(days=d)).date().isoformat()] = [0, 0]
    for i in incs:
        if (k := i.detected_at.date().isoformat()) in daily:
            daily[k][0] += 1
        if i.resolved_at and (k := i.resolved_at.date().isoformat()) in daily:
            daily[k][1] += 1

    return Summary(
        window_days=days,
        since=since,
        generated_at=now,
        open_total=len(open_rows),
        open_by_status=dict(Counter(r.status for r in open_rows)),
        open_by_severity=dict(Counter(r.severity for r in open_rows)),
        detected=len(incs),
        resolved=sum(i.resolved_at is not None for i in incs),
        escalated=sum(i.status == "escalated" for i in incs),
        by_mode=dict(Counter(i.mode for i in incs)),
        by_fault_class=dict(Counter(i.fault_class for i in incs if i.fault_class)),
        mtta=duration(mtta),
        mttr=duration(mttr),
        time_to_detect=duration(ttd),
        root_cause_rate=(
            round(sum(i.fault_class is not None for i in investigated) / len(investigated), 3)
            if investigated
            else None
        ),
        hypotheses=dict(Counter(hyps)),
        actions_by_status=dict(Counter(a.status for a in acts)),
        verification=dict(verification),
        agents=agent_stats,
        tokens=sum(s.tokens for s in agent_stats),
        cost_usd=round(sum(s.cost_usd for s in agent_stats), 6),
        daily=[DayCount(day=k, detected=v[0], resolved=v[1]) for k, v in daily.items()],
    )


__all__ = ["duration", "router"]
