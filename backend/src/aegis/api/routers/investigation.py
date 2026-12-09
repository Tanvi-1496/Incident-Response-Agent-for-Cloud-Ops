"""Read APIs behind the Investigation Workspace: hypotheses and their falsification tests, the Evidence Ledger
(with replay), agent runs with their tool and model calls, and the Agent Decision Graph."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aegis.api.deps import Principal, current_principal, db_session, require_role
from aegis.core.errors import NotFoundError, ValidationFailed
from aegis.db.models import ActionProposal, AgentRun, EvidenceItem, Hypothesis, LLMCall, ToolCall
from aegis.incidents import service
from aegis.security.rbac import Role
from aegis.telemetry.catalogue import TemplateError
from aegis.telemetry.evidence import replay_evidence

router = APIRouter(prefix="/api/v1", tags=["investigation"])


class TestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    template: str
    params: dict[str, Any]
    expectation: dict[str, Any]
    rationale: str
    outcome: str
    observed: dict[str, Any] | None
    evidence_key: str | None
    weight: float


class HypothesisOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    label: str
    round: int
    title: str
    statement: str
    fault_class: str
    component: str
    prior: float
    confidence: float
    status: str
    relation: str
    supporting: list[str]
    contradicting: list[str]
    reasoning: str
    is_root_cause: bool = False
    tests: list[TestOut] = []


class EvidenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    key: str
    kind: str
    source: str
    template: str | None
    query: str
    params: dict[str, Any]
    window_start: datetime | None
    window_end: datetime | None
    summary: str
    verdict: str = "no_data"
    captured_by: str
    captured_at: datetime
    result_digest: str
    replay_count: int
    last_replay_digest: str | None
    last_replayed_at: datetime | None


class EvidenceDetail(EvidenceOut):
    result: dict[str, Any]


class ToolCallOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    tool: str
    args: dict[str, Any]
    status: str
    duration_ms: int
    evidence_key: str | None
    error: str | None
    ts: datetime


class LLMCallOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    provider: str
    model: str
    tokens_in: int
    tokens_out: int
    latency_ms: int
    cost_usd: float
    ok: bool
    error: str | None
    fallback_from: str | None
    ts: datetime


class AgentRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    agent: str
    status: str
    round: int
    started_at: datetime
    ended_at: datetime | None
    tokens_in: int
    tokens_out: int
    cost_usd: float
    provider: str | None
    model: str | None
    retries: int
    error: str | None
    output_summary: str | None
    tool_calls: list[ToolCallOut] = []
    llm_calls: list[LLMCallOut] = []


def _ev_out(e: EvidenceItem, cls: type[EvidenceOut] = EvidenceOut) -> EvidenceOut:
    out = cls.model_validate(e)
    out.verdict = str(
        (e.result or {}).get("stats", {}).get("verdict") or (e.result or {}).get("verdict") or "no_data"
    )
    return out


@router.get("/incidents/{key}/hypotheses", response_model=list[HypothesisOut], summary="Hypotheses and tests")
async def hypotheses(
    key: str, session: AsyncSession = Depends(db_session), _: Principal = Depends(current_principal)
) -> list[HypothesisOut]:
    inc = await service.get_incident(session, key)
    rows = (
        (
            await session.execute(
                select(Hypothesis).where(Hypothesis.incident_id == inc.id).order_by(Hypothesis.label)
            )
        )
        .scalars()
        .all()
    )
    out = []
    for h in rows:
        o = HypothesisOut.model_validate(h)
        o.is_root_cause = h.id == inc.root_cause_hypothesis_id
        out.append(o)
    return out


@router.get("/incidents/{key}/evidence", response_model=list[EvidenceOut], summary="Evidence Ledger")
async def evidence(
    key: str,
    kind: list[str] | None = Query(default=None),
    session: AsyncSession = Depends(db_session),
    _: Principal = Depends(current_principal),
) -> list[EvidenceOut]:
    inc = await service.get_incident(session, key)
    stmt = select(EvidenceItem).where(EvidenceItem.incident_id == inc.id)
    if kind:
        stmt = stmt.where(EvidenceItem.kind.in_(kind))
    rows = (await session.execute(stmt.order_by(EvidenceItem.key))).scalars().all()
    return [_ev_out(e) for e in rows]


@router.get(
    "/evidence/{ekey}", response_model=EvidenceDetail, summary="One evidence item with its stored result"
)
async def evidence_item(
    ekey: str, session: AsyncSession = Depends(db_session), _: Principal = Depends(current_principal)
) -> EvidenceOut:
    e = (await session.execute(select(EvidenceItem).where(EvidenceItem.key == ekey))).scalar_one_or_none()
    if e is None:
        raise NotFoundError(f"No evidence {ekey}")
    return _ev_out(e, EvidenceDetail)


@router.post("/evidence/{ekey}/replay", summary="Re-run the stored query over its stored window")
async def replay(ekey: str, _: Principal = Depends(require_role(Role.RESPONDER))) -> dict[str, Any]:
    try:
        r = await replay_evidence(ekey)
    except KeyError as e:
        raise NotFoundError(f"No evidence {ekey}") from e
    except TemplateError as e:
        raise ValidationFailed(f"{ekey} is derived evidence and cannot be replayed: {e}") from e
    return asdict(r)


@router.get(
    "/incidents/{key}/agents", response_model=list[AgentRunOut], summary="Agent runs with tool/model calls"
)
async def agents(
    key: str, session: AsyncSession = Depends(db_session), _: Principal = Depends(current_principal)
) -> list[AgentRunOut]:
    inc = await service.get_incident(session, key)
    runs = (
        (
            await session.execute(
                select(AgentRun).where(AgentRun.incident_id == inc.id).order_by(AgentRun.started_at)
            )
        )
        .scalars()
        .all()
    )
    tools = (
        (await session.execute(select(ToolCall).where(ToolCall.incident_id == inc.id).order_by(ToolCall.ts)))
        .scalars()
        .all()
    )
    llms = (
        (await session.execute(select(LLMCall).where(LLMCall.incident_id == inc.id).order_by(LLMCall.ts)))
        .scalars()
        .all()
    )
    out = []
    for r in runs:
        o = AgentRunOut.model_validate(r)
        o.tool_calls = [ToolCallOut.model_validate(t) for t in tools if t.agent_run_id == r.id]
        o.llm_calls = [LLMCallOut.model_validate(c) for c in llms if c.agent_run_id == r.id]
        out.append(o)
    return out


@router.get(
    "/incidents/{key}/decision-graph", summary="Agent Decision Graph: who produced what, and what it supports"
)
async def decision_graph(
    key: str, session: AsyncSession = Depends(db_session), _: Principal = Depends(current_principal)
) -> dict[str, Any]:
    """Nodes: agents, evidence, hypotheses, falsification tests, actions. Edges carry their meaning
    (collected, proposed, supports, contradicts, tested_by, observed, cites, addresses). Built from the records,
    not from model output, so every edge can be checked."""
    inc = await service.get_incident(session, key)
    runs = (await session.execute(select(AgentRun).where(AgentRun.incident_id == inc.id))).scalars().all()
    evs = (
        (await session.execute(select(EvidenceItem).where(EvidenceItem.incident_id == inc.id)))
        .scalars()
        .all()
    )
    hyps = (await session.execute(select(Hypothesis).where(Hypothesis.incident_id == inc.id))).scalars().all()
    acts = (
        (await session.execute(select(ActionProposal).where(ActionProposal.incident_id == inc.id)))
        .scalars()
        .all()
    )
    tools = (await session.execute(select(ToolCall).where(ToolCall.incident_id == inc.id))).scalars().all()
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    agent_of_run = {r.id: r.agent for r in runs}
    for agent in sorted({r.agent for r in runs}):
        rs = [r for r in runs if r.agent == agent]
        nodes.append(
            {
                "id": f"agent:{agent}",
                "type": "agent",
                "label": agent,
                "status": "failed" if any(r.status == "failed" for r in rs) else rs[-1].status,
                "tokens": sum(r.tokens_in + r.tokens_out for r in rs),
                "summary": rs[-1].output_summary,
            }
        )
    ev_keys = {e.key for e in evs}
    for e in evs:
        nodes.append(
            {
                "id": e.key,
                "type": "evidence",
                "label": e.template or e.kind,
                "kind": e.kind,
                "summary": e.summary[:240],
                "verdict": (e.result or {}).get("stats", {}).get("verdict"),
            }
        )
    seen_edges: set[tuple[str, str, str]] = set()

    def edge(src: str, dst: str, rel: str) -> None:
        if (src, dst, rel) not in seen_edges:
            seen_edges.add((src, dst, rel))
            edges.append({"source": src, "target": dst, "relation": rel})

    for t in tools:
        if t.evidence_key in ev_keys and t.agent_run_id in agent_of_run:
            edge(f"agent:{agent_of_run[t.agent_run_id]}", t.evidence_key, "collected")
    for e in evs:
        if e.kind in ("test", "knowledge") and f"agent:{e.captured_by}" in {n["id"] for n in nodes}:
            edge(f"agent:{e.captured_by}", e.key, "derived")
    for h in hyps:
        hid = f"hyp:{h.label}"
        nodes.append(
            {
                "id": hid,
                "type": "hypothesis",
                "label": f"{h.label} {h.title}",
                "status": h.status,
                "confidence": h.confidence,
                "root_cause": h.id == inc.root_cause_hypothesis_id,
            }
        )
        edge("agent:rca", hid, "proposed")
        for k in h.supporting:
            if k in ev_keys:
                edge(k, hid, "supports")
        for k in h.contradicting:
            if k in ev_keys:
                edge(k, hid, "contradicts")
        for ft in h.tests:
            tid = f"test:{ft.id}"
            nodes.append({"id": tid, "type": "test", "label": ft.template, "outcome": ft.outcome})
            edge(hid, tid, "tested_by")
            if ft.evidence_key in ev_keys:
                edge(ft.evidence_key, tid, "observed")
    hyp_label = {h.id: h.label for h in hyps}
    for a in acts:
        nodes.append(
            {
                "id": a.key,
                "type": "action",
                "label": a.action_type,
                "status": a.status,
                "tier": a.risk_tier,
                "rci": (a.rci or {}).get("score"),
            }
        )
        if a.hypothesis_id in hyp_label:
            edge(a.key, f"hyp:{hyp_label[a.hypothesis_id]}", "addresses")
        for k in a.evidence:
            if k in ev_keys:
                edge(a.key, k, "cites")
    return {"incident": inc.key, "nodes": nodes, "edges": edges}
