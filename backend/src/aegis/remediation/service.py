"""Shared remediation operations used by the remediation graph and the actions API."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import select

from aegis.core.clock import utcnow
from aegis.core.config import get_settings
from aegis.core.hashing import sha256_of
from aegis.db.models import ActionProposal, Hypothesis, Incident, MemoryItem
from aegis.remediation import rci
from aegis.remediation.client import WardenClient, WardenError
from aegis.remediation.planner import FAULT_ACTIONS


def action_digest(p: ActionProposal) -> str:
    """What a human approves: exactly this action, target, parameters and pre-flight state. Any change to one of
    them (including the target's state, through the pre-flight digest) invalidates the approval."""
    return sha256_of(
        {
            "proposal": p.key,
            "action": p.action_type,
            "target": p.target,
            "params": p.params,
            "precondition_hash": p.precondition_hash,
        }
    )


def warden_request(
    inc: Incident, p: ActionProposal, approvals: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    return {
        "proposal": p.key,
        "incident": inc.key,
        "action": p.action_type,
        "target": {"namespace": p.target["namespace"], "name": p.target["name"]},
        "params": p.params,
        "approvals": approvals or [],
        "precondition_hash": p.precondition_hash,
    }


async def action_history(db: Any, fault_class: str, action: str) -> list[bool]:
    rows = (
        await db.execute(
            select(MemoryItem.action_succeeded).where(
                MemoryItem.fault_class == fault_class,
                MemoryItem.action_type == action,
                MemoryItem.action_succeeded.is_not(None),
            )
        )
    ).scalars()
    return [bool(x) for x in rows]


async def score(db: Any, p: ActionProposal, hyp: Hypothesis, runbook_actions: list[str]) -> dict[str, Any]:
    pf = p.preflight
    return rci.compute(
        hypothesis_confidence=hyp.confidence,
        hypothesis_status=hyp.status,
        action=p.action_type,
        tier=p.risk_tier or "CRITICAL",
        fault_class=hyp.fault_class,
        runbook_actions=runbook_actions,
        baseline_actions=[a for a, _ in FAULT_ACTIONS.get(hyp.fault_class, [])],
        preflight_ok=None if pf is None or "error" in pf else bool(pf.get("ok")),
        history=await action_history(db, hyp.fault_class, p.action_type),
    )


async def run_preflight(db: Any, inc: Incident, p: ActionProposal, hyp: Hypothesis | None) -> dict[str, Any]:
    """Ask Warden to pre-flight the action; store the result, the state digest and the refreshed RCI."""
    try:
        pf = await WardenClient().preflight(warden_request(inc, p))
    except WardenError as e:
        pf = {"ok": False, "error": e.detail, "status": e.status, "checks": []}
    pf["at"] = utcnow().isoformat()
    p.preflight = pf
    p.precondition_hash = pf.get("state_digest")
    if pf.get("ok"):
        p.status = "approval_pending"
        p.approval_expires_at = utcnow() + timedelta(minutes=get_settings().approval_ttl_minutes)
    elif "error" in pf:
        p.status = "proposed"  # Warden unavailable: the action is neither cleared nor refused
    else:
        p.status = "preflight_failed"
        p.approval_expires_at = None
    if hyp is not None:
        runbook = list((p.rci or {}).get("runbook_actions", []))
        p.rci = await score(db, p, hyp, runbook) | {"runbook_actions": runbook}
    return pf
