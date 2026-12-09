"""RCA Explorer: hypotheses and Tribunal outcomes across incidents."""

from __future__ import annotations

from collections import Counter
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aegis.api.deps import Principal, current_principal, db_session
from aegis.db.models import Hypothesis, Incident, OperatorFeedback

router = APIRouter(prefix="/api/v1/rca", tags=["rca"])


class HypothesisRow(BaseModel):
    incident: str
    incident_title: str
    incident_status: str
    label: str
    title: str
    fault_class: str
    component: str
    status: str
    relation: str
    prior: float
    confidence: float
    is_root_cause: bool
    tests: list[dict[str, Any]]


class FaultStats(BaseModel):
    fault_class: str
    hypotheses: int
    by_status: dict[str, int]
    named_root_cause: int
    operator: dict[str, int]  # operator feedback verdicts on incidents where this class was the root cause


class TestStats(BaseModel):
    template: str
    runs: int
    by_outcome: dict[str, int]


class RcaSummary(BaseModel):
    hypotheses: int
    incidents: int
    faults: list[FaultStats]
    tests: list[TestStats]


@router.get("/hypotheses", response_model=list[HypothesisRow], summary="Hypotheses across incidents")
async def hypotheses(
    status: str | None = Query(default=None, max_length=16),
    fault_class: str | None = Query(default=None, max_length=64),
    root_cause_only: bool = False,
    limit: int = Query(default=200, ge=1, le=1000),
    session: AsyncSession = Depends(db_session),
    _: Principal = Depends(current_principal),
) -> list[HypothesisRow]:
    stmt = select(Hypothesis, Incident).join(Incident, Incident.id == Hypothesis.incident_id)
    if status:
        stmt = stmt.where(Hypothesis.status == status)
    if fault_class:
        stmt = stmt.where(Hypothesis.fault_class == fault_class)
    if root_cause_only:
        stmt = stmt.where(Incident.root_cause_hypothesis_id == Hypothesis.id)
    rows = (
        await session.execute(stmt.order_by(Incident.detected_at.desc(), Hypothesis.label).limit(limit))
    ).all()
    return [
        HypothesisRow(
            incident=i.key,
            incident_title=i.title,
            incident_status=i.status,
            label=h.label,
            title=h.title,
            fault_class=h.fault_class,
            component=h.component,
            status=h.status,
            relation=h.relation,
            prior=h.prior,
            confidence=h.confidence,
            is_root_cause=i.root_cause_hypothesis_id == h.id,
            tests=[
                {"template": t.template, "outcome": t.outcome, "evidence": t.evidence_key} for t in h.tests
            ],
        )
        for h, i in rows
    ]


@router.get("/summary", response_model=RcaSummary, summary="Tribunal outcomes by fault class and by test")
async def summary(
    session: AsyncSession = Depends(db_session), _: Principal = Depends(current_principal)
) -> RcaSummary:
    rows = (
        await session.execute(
            select(Hypothesis, Incident).join(Incident, Incident.id == Hypothesis.incident_id)
        )
    ).all()
    fb = (await session.execute(select(OperatorFeedback.incident_id, OperatorFeedback.verdict))).all()
    feedback: dict[Any, Counter[str]] = {}
    for inc_id, verdict in fb:
        feedback.setdefault(inc_id, Counter())[verdict] += 1

    faults: dict[str, dict[str, Any]] = {}
    tests: dict[str, Counter[str]] = {}
    for h, i in rows:
        f = faults.setdefault(h.fault_class, {"n": 0, "status": Counter(), "root": 0, "op": Counter()})
        f["n"] += 1
        f["status"][h.status] += 1
        if i.root_cause_hypothesis_id == h.id:
            f["root"] += 1
            f["op"].update(feedback.get(i.id, Counter()))
        for t in h.tests:
            tests.setdefault(t.template, Counter())[t.outcome] += 1
    return RcaSummary(
        hypotheses=len(rows),
        incidents=len({i.id for _, i in rows}),
        faults=[
            FaultStats(
                fault_class=k,
                hypotheses=v["n"],
                by_status=dict(v["status"]),
                named_root_cause=v["root"],
                operator=dict(v["op"]),
            )
            for k, v in sorted(faults.items(), key=lambda kv: -kv[1]["n"])
        ],
        tests=[
            TestStats(template=k, runs=sum(c.values()), by_outcome=dict(c))
            for k, c in sorted(tests.items(), key=lambda kv: -sum(kv[1].values()))
        ],
    )
