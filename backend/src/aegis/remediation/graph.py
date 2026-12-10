"""The remediation graph.

    plan → preflight → await_approval ⏸ → execute → verify → report
                 └────────── (nothing cleared / rejected / failed) ──────────→ report

``await_approval`` suspends the graph with LangGraph ``interrupt()``; the run is check-pointed to Postgres and
resumed by a worker job only after the API has validated and recorded a human decision (role, TTL, digest).
The model participates only in ``plan`` (which catalogue actions to propose) and the report narrative. Every
step that changes something goes through Warden, which re-validates on its own.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from sqlalchemy import func, select

from aegis.core.clock import utcnow
from aegis.core.config import get_settings
from aegis.core.logging import get_logger
from aegis.db.models import ActionProposal, Alert, EvidenceItem, Hypothesis, Incident, action_seq
from aegis.db.session import session_scope
from aegis.incidents import service
from aegis.incidents.lifecycle import Status, can_transition
from aegis.llm import LLMRouter
from aegis.llm.usage import DbUsageSink
from aegis.orchestration.runs import agent_run
from aegis.remediation.catalogue import CATALOGUE
from aegis.remediation.client import WardenClient, WardenError
from aegis.remediation.planner import plan_request, sanitise_plan
from aegis.remediation.report import generate_report
from aegis.remediation.service import run_preflight, score, warden_request
from aegis.remediation.verify import as_dicts, overall, verify_recovery
from aegis.sentinel.registry import detection_config

log = get_logger(__name__)
ACTOR = "aegis"


class RemediationState(TypedDict, total=False):
    incident_key: str
    incident_id: str
    thread_id: str
    proposals: list[str]
    decision: dict[str, Any]
    execution: dict[str, Any]
    verification: dict[str, Any]
    outcome: str
    report: str


def now() -> datetime:
    """Indirection so tests can move the verifier's clock (fixture telemetry is relative to "now")."""
    return utcnow()


async def _move(db: Any, inc: Incident, to: Status, reason: str) -> None:
    if inc.status != to.value and can_transition(inc.status, to.value):
        await service.transition(db, inc, to, actor=ACTOR, reason=reason)


async def plan_node(state: RemediationState) -> dict[str, Any]:
    async with session_scope() as db:
        inc = (await db.execute(select(Incident).where(Incident.key == state["incident_key"]))).scalar_one()
        if inc.root_cause_hypothesis_id is None:
            return {"incident_id": str(inc.id), "proposals": [], "outcome": "no_root_cause"}
        hyp = await db.get(Hypothesis, inc.root_cause_hypothesis_id)
        assert hyp is not None
        hyp_d = {
            "label": hyp.label,
            "title": hyp.title,
            "statement": hyp.statement,
            "fault_class": hyp.fault_class,
            "component": hyp.component,
            "confidence": hyp.confidence,
        }
        evs = (
            await db.execute(
                select(EvidenceItem.key, EvidenceItem.template, EvidenceItem.summary).where(
                    EvidenceItem.key.in_(hyp.supporting)
                )
            )
        ).all()
        evidence = [{"key": k, "template": t, "summary": s} for k, t, s in evs]
        kb = (
            await db.execute(
                select(EvidenceItem.result).where(
                    EvidenceItem.incident_id == inc.id,
                    EvidenceItem.template == "kb:retrieval",
                    EvidenceItem.params["hypothesis"].astext == hyp.label,
                )
            )
        ).scalar_one_or_none()
        citations = (kb or {}).get("results", [])
        namespace = inc.namespace or "meridian"
        valid = set(
            (await db.execute(select(EvidenceItem.key).where(EvidenceItem.incident_id == inc.id))).scalars()
        )
        inc_id = inc.id
    runbook_actions = sorted({a for c in citations for a in c.get("actions", [])})
    async with agent_run(inc_id, "remediation") as run:
        res = await LLMRouter(sink=DbUsageSink(agent_run_id=run.id)).run(
            plan_request(str(inc_id), hyp_d, evidence, citations)
        )
        kept, notes = sanitise_plan(res.value, namespace, hyp.component, valid)
        thread = state.get("thread_id")
        keys: list[str] = []
        async with session_scope() as db:
            inc2 = await db.get(Incident, inc_id)
            assert inc2 is not None
            inc = inc2
            for rank, a in enumerate(kept, 1):
                seq = (await db.execute(select(action_seq.next_value()))).scalar_one()
                p = ActionProposal(
                    key=f"ACT-{seq:04d}",
                    incident_id=inc.id,
                    hypothesis_id=hyp.id,
                    action_type=a["action"],
                    target=a["target"],
                    params=a["params"],
                    rationale=a["rationale"],
                    expected_benefit=a["expected_benefit"],
                    side_effects=a["side_effects"],
                    evidence=a["evidence"],
                    rank=rank,
                    risk_tier=a["tier"],
                    status="proposed",
                    plan_thread=thread,
                )
                p.rci = await score(db, p, hyp, runbook_actions) | {"runbook_actions": runbook_actions}
                db.add(p)
                keys.append(p.key)
            if keys:
                await _move(
                    db,
                    inc,
                    Status.REMEDIATION_PROPOSED,
                    f"{len(keys)} action(s) proposed: {', '.join(a['action'] for a in kept)}",
                )
            else:
                await _move(db, inc, Status.ESCALATED, "no safe catalogue action fits this root cause")
            await service.record_event(
                db,
                inc,
                "agent.remediation",
                ACTOR,
                "Remediation plan: "
                + ("; ".join(f"{k} {a['action']}" for k, a in zip(keys, kept, strict=True)) or "none"),
                {"proposals": keys, "dropped": notes, "provider": res.provider},
            )
        run.summary = f"{len(keys)} proposal(s) via {res.provider}" + (
            f"; {'; '.join(notes)}" if notes else ""
        )
    return {"incident_id": str(inc_id), "proposals": keys, **({} if keys else {"outcome": "no_action"})}


async def preflight_node(state: RemediationState) -> dict[str, Any]:
    cleared: list[str] = []
    async with agent_run(state["incident_id"], "preflight") as run, session_scope() as db:
        inc = await db.get(Incident, uuid.UUID(state["incident_id"]))
        assert inc is not None
        hyp = await db.get(Hypothesis, inc.root_cause_hypothesis_id) if inc.root_cause_hypothesis_id else None
        props = (
            (
                await db.execute(
                    select(ActionProposal)
                    .where(ActionProposal.key.in_(state["proposals"]))
                    .order_by(ActionProposal.rank)
                )
            )
            .scalars()
            .all()
        )
        lines = []
        for p in props:
            pf = await run_preflight(db, inc, p, hyp)
            failed = [c["name"] for c in pf.get("checks", []) if not c["ok"]]
            lines.append(
                f"{p.key} {p.action_type}: "
                + ("cleared" if pf.get("ok") else pf.get("error") or f"failed {', '.join(failed)}")
            )
            if pf.get("ok"):
                cleared.append(p.key)
        if cleared:
            await _move(db, inc, Status.APPROVAL_PENDING, f"awaiting human approval of {', '.join(cleared)}")
        else:
            await _move(
                db, inc, Status.ESCALATED, "no proposed action passed pre-flight: " + "; ".join(lines)
            )
        await service.record_event(
            db, inc, "remediation.preflight", ACTOR, "Pre-flight: " + "; ".join(lines), {"cleared": cleared}
        )
        run.summary = "; ".join(lines)
    return {} if cleared else {"outcome": "preflight_failed"}


async def await_approval(state: RemediationState) -> dict[str, Any]:
    """Suspend until a human decides. The resume value was validated and recorded by the API."""
    decision: dict[str, Any] = interrupt({"incident": state["incident_key"], "proposals": state["proposals"]})
    if decision.get("decision") != "approved":
        async with session_scope() as db:
            inc = await db.get(Incident, uuid.UUID(state["incident_id"]))
            assert inc is not None
            await _move(
                db,
                inc,
                Status.ESCALATED,
                f"remediation rejected by {decision.get('user')}: {decision.get('reason', '')}"[:500],
            )
        return {"decision": decision, "outcome": "rejected"}
    return {"decision": decision}


async def execute_node(state: RemediationState) -> dict[str, Any]:
    d = state["decision"]
    async with agent_run(state["incident_id"], "execution") as run:
        async with session_scope() as db:
            inc = await db.get(Incident, uuid.UUID(state["incident_id"]))
            p = (
                await db.execute(select(ActionProposal).where(ActionProposal.key == d["proposal"]))
            ).scalar_one()
            assert inc is not None
            await _move(db, inc, Status.EXECUTING, f"executing {p.key} {p.action_type} on {p.target['name']}")
            p.status = "executing"
            req = warden_request(inc, p, [d["approval"]])
        try:
            result = await WardenClient().execute(req)
            ok, err = True, None
        except WardenError as e:
            result, ok, err = {"error": e.detail, "status": e.status}, False, e.detail
        async with session_scope() as db:
            inc = await db.get(Incident, uuid.UUID(state["incident_id"]))
            p = (
                await db.execute(select(ActionProposal).where(ActionProposal.key == d["proposal"]))
            ).scalar_one()
            assert inc is not None
            p.result = {"execution": result}
            p.status = "executed" if ok else "failed"
            p.executed_at = utcnow() if ok else None
            if ok and result.get("rollback"):
                p.rollback = result["rollback"]
            if ok:
                sim = " (local simulation)" if result.get("simulated") else ""
                from aegis.changes.service import record_change

                # AEGIS's own actions belong in the change log: the next investigation must see them.
                await record_change(
                    db,
                    ts=p.executed_at or utcnow(),
                    kind="remediation",
                    target=str(p.target["name"]),
                    namespace=str(p.target.get("namespace") or "meridian"),
                    revision=p.key,
                    summary=f"AEGIS {p.action_type} on {p.target['name']} for {inc.key} "
                    f"via the {result.get('executor')} executor{sim}",
                    details={"action": p.key, "incident": inc.key, "params": p.params},
                    source="aegis-warden",
                    dedup_key=f"action:{p.key}",
                )
                await _move(
                    db,
                    inc,
                    Status.VERIFYING,
                    f"{p.action_type} executed by {result.get('executor')}{sim}; verifying recovery",
                )
            else:
                await _move(db, inc, Status.FAILED, f"execution of {p.key} failed: {err}"[:500])
            run.summary = f"{p.key} {p.action_type}: " + ("executed" if ok else f"failed ({err})")
    return {"execution": {"ok": ok, **result}} | ({} if ok else {"outcome": "execution_failed"})


async def verify_node(state: RemediationState) -> dict[str, Any]:
    s = get_settings()
    key = state["decision"]["proposal"]
    async with session_scope() as db:
        p = (await db.execute(select(ActionProposal).where(ActionProposal.key == key))).scalar_one()
        inc = await db.get(Incident, uuid.UUID(state["incident_id"]))
        assert inc is not None and p.executed_at is not None
        first_alert = (
            await db.execute(select(func.min(Alert.starts_at)).where(Alert.incident_id == inc.id))
        ).scalar()
        onset = min(x for x in (first_alert, inc.fault_started_at, inc.detected_at) if x is not None)
        executed_at, component = p.executed_at, p.target["name"]
        hyp = await db.get(Hypothesis, p.hypothesis_id) if p.hypothesis_id else None
        sup = hyp.supporting if hyp else []
        degraded = {
            str(t)
            for t in (
                await db.execute(
                    select(EvidenceItem.template).where(
                        EvidenceItem.key.in_(sup),
                        EvidenceItem.result["stats"]["verdict"].astext == "degraded",
                    )
                )
            ).scalars()
        }
    # Settle for half the window, then judge on the second half: the action's own disruption is not counted.
    settle_from = executed_at + timedelta(seconds=s.recovery_window_s // 2)
    wait = (executed_at + timedelta(seconds=s.recovery_window_s) - now()).total_seconds()
    if wait > 0:
        await asyncio.sleep(wait)
    signals = CATALOGUE[p.action_type].fixes or ("error_ratio", "latency_p95")
    async with agent_run(state["incident_id"], "verification_recovery") as run:
        verdicts = await verify_recovery(
            uuid.UUID(state["incident_id"]),
            component,
            signals,
            degraded,
            onset - timedelta(minutes=2),
            settle_from,
            now(),
            detection_config(s).threshold,
            run.id,
        )
        outcome = overall(verdicts)
        summary = f"Recovery {outcome}: " + "; ".join(f"{v.signal} {v.status}" for v in verdicts)
        ver = {
            "outcome": outcome,
            "signals": as_dicts(verdicts),
            "settle_from": settle_from.isoformat(),
            "judged_at": now().isoformat(),
        }
        async with session_scope() as db:
            inc = await db.get(Incident, uuid.UUID(state["incident_id"]))
            p = (await db.execute(select(ActionProposal).where(ActionProposal.key == key))).scalar_one()
            assert inc is not None
            p.result = {**(p.result or {}), "verification": ver}
            p.status = "verified" if outcome == "verified" else "unverified"
            if outcome == "verified":
                await _move(db, inc, Status.RESOLVED, summary)
            else:
                await _move(
                    db, inc, Status.ESCALATED, summary + ("; rollback available" if p.rollback else "")
                )
            await service.record_event(
                db,
                inc,
                "remediation.verification",
                ACTOR,
                summary,
                {"evidence": [v.evidence for v in verdicts if v.evidence]},
            )
        run.summary = summary
    return {
        "verification": ver,
        "outcome": "resolved" if outcome == "verified" else f"verification_{outcome}",
    }


async def report_node(state: RemediationState) -> dict[str, Any]:
    async with agent_run(state["incident_id"], "reporting") as run:
        rep = await generate_report(
            uuid.UUID(state["incident_id"]), LLMRouter(sink=DbUsageSink(agent_run_id=run.id))
        )
        async with session_scope() as db:
            inc = await db.get(Incident, uuid.UUID(state["incident_id"]))
            assert inc is not None
            await service.record_event(
                db,
                inc,
                "report.generated",
                ACTOR,
                f"Incident report generated ({rep.kind})",
                {"report_id": str(rep.id)},
            )
        run.summary = f"{rep.kind} report, {len(rep.markdown)} characters"
    return {"report": str(rep.id)}


def _after_plan(state: RemediationState) -> str:
    return "preflight" if state.get("proposals") else "report"


def _after_preflight(state: RemediationState) -> str:
    return "report" if state.get("outcome") else "await_approval"


def _after_approval(state: RemediationState) -> str:
    return "report" if state.get("outcome") else "execute"


def _after_execute(state: RemediationState) -> str:
    return "report" if state.get("outcome") else "verify"


def build_remediation_graph() -> StateGraph[RemediationState, Any, Any, Any]:
    g: StateGraph[RemediationState, Any, Any, Any] = StateGraph(RemediationState)
    g.add_node("plan", plan_node, timeout=240)
    g.add_node("preflight", preflight_node, timeout=180)
    g.add_node("await_approval", await_approval)
    g.add_node("execute", execute_node, timeout=180)
    g.add_node("verify", verify_node, timeout=1800)
    g.add_node("report", report_node, timeout=180)
    g.add_edge(START, "plan")
    g.add_conditional_edges("plan", _after_plan, ["preflight", "report"])
    g.add_conditional_edges("preflight", _after_preflight, ["await_approval", "report"])
    g.add_conditional_edges("await_approval", _after_approval, ["execute", "report"])
    g.add_conditional_edges("execute", _after_execute, ["verify", "report"])
    g.add_edge("verify", "report")
    g.add_edge("report", END)
    return g
