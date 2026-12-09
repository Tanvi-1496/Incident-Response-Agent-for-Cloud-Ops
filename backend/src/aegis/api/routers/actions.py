"""Remediation actions: proposals, pre-flight, human approval, rollback, and incident reports.

The API never executes an action. Approving validates the decision (role for the risk tier, approval window,
and the digest of exactly what was shown to the approver), records it, and resumes the suspended remediation
graph through a job; execution itself happens in Warden, which re-validates everything.
"""

from __future__ import annotations

import hmac
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aegis.api.deps import Principal, current_principal, db_session, require_role
from aegis.audit.chain import append_audit
from aegis.core.clock import utcnow
from aegis.core.errors import ConflictError, NotFoundError, PermissionDenied, UpstreamError, ValidationFailed
from aegis.db.models import ActionProposal, Approval, Hypothesis, Incident, IncidentReport
from aegis.events.bus import enqueue_job, publish
from aegis.incidents import service
from aegis.incidents.lifecycle import Status
from aegis.remediation.catalogue import CATALOGUE
from aegis.remediation.client import WardenClient, WardenError
from aegis.remediation.service import action_digest, run_preflight
from aegis.security.rbac import APPROVAL_ROLE_FOR_TIER, Role, role_at_least

router = APIRouter(prefix="/api/v1", tags=["remediation"])


class ActionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    key: str
    action_type: str
    title: str = ""
    target: dict[str, Any]
    params: dict[str, Any]
    rationale: str
    expected_benefit: str
    side_effects: str
    reversible: bool = False
    evidence: list[str]
    rank: int
    risk_tier: str | None
    required_role: str | None = None
    rci: dict[str, Any] | None
    status: str
    preflight: dict[str, Any] | None
    precondition_hash: str | None
    approval_expires_at: datetime | None
    action_digest: str = ""
    result: dict[str, Any] | None
    rollback: dict[str, Any] | None
    executed_at: datetime | None
    created_at: datetime


class DecisionIn(BaseModel):
    action_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    reason: str = Field(default="", max_length=500)
    authorise_high: bool = False


class RejectIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class ReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: str
    markdown: str
    data: dict[str, Any]
    created_at: datetime


def to_out(p: ActionProposal) -> ActionOut:
    out = ActionOut.model_validate(p)
    spec = CATALOGUE.get(p.action_type)
    if spec:
        out.title, out.reversible = spec.title, spec.reversible
    role = APPROVAL_ROLE_FOR_TIER.get(p.risk_tier or "")
    out.required_role = role.value if role else None
    out.action_digest = action_digest(p)
    return out


async def _get(session: AsyncSession, key: str) -> tuple[ActionProposal, Incident]:
    p = (await session.execute(select(ActionProposal).where(ActionProposal.key == key))).scalar_one_or_none()
    if p is None:
        raise NotFoundError(f"No action {key}")
    inc = await session.get(Incident, p.incident_id)
    assert inc is not None
    return p, inc


@router.get(
    "/incidents/{key}/actions", response_model=list[ActionOut], summary="Proposed remediation actions"
)
async def list_actions(
    key: str, session: AsyncSession = Depends(db_session), _: Principal = Depends(current_principal)
) -> list[ActionOut]:
    inc = await service.get_incident(session, key)
    rows = (
        (
            await session.execute(
                select(ActionProposal)
                .where(ActionProposal.incident_id == inc.id)
                .order_by(ActionProposal.created_at.desc(), ActionProposal.rank)
            )
        )
        .scalars()
        .all()
    )
    return [to_out(r) for r in rows]


@router.get("/actions/{key}", response_model=ActionOut, summary="One proposed action")
async def get_action(
    key: str, session: AsyncSession = Depends(db_session), _: Principal = Depends(current_principal)
) -> ActionOut:
    p, _inc = await _get(session, key)
    return to_out(p)


@router.post(
    "/incidents/{key}/remediate", status_code=202, summary="Plan remediation for the identified root cause"
)
async def plan_remediation(
    key: str,
    session: AsyncSession = Depends(db_session),
    p: Principal = Depends(require_role(Role.RESPONDER)),
) -> dict[str, str]:
    inc = await service.get_incident(session, key)
    if inc.status != Status.ROOT_CAUSE_IDENTIFIED.value:
        raise ConflictError(f"Remediation is planned for an identified root cause; {key} is {inc.status}")
    await service.record_event(
        session, inc, "remediation_requested", p.username, "Remediation plan requested"
    )
    await session.commit()
    await enqueue_job("remediate", {"incident": inc.key})
    return {"status": "queued"}


@router.post("/actions/{key}/preflight", response_model=ActionOut, summary="Re-run the pre-flight simulation")
async def preflight(
    key: str,
    session: AsyncSession = Depends(db_session),
    user: Principal = Depends(require_role(Role.RESPONDER)),
) -> ActionOut:
    p, inc = await _get(session, key)
    if p.status not in ("proposed", "preflight_failed", "approval_pending"):
        raise ConflictError(f"{key} is {p.status}; pre-flight applies only before approval")
    if inc.status != Status.APPROVAL_PENDING.value and p.plan_thread is None:
        raise ConflictError(f"{inc.key} is not awaiting approval")
    hyp = await session.get(Hypothesis, p.hypothesis_id) if p.hypothesis_id else None
    pf = await run_preflight(session, inc, p, hyp)
    await service.record_event(
        session,
        inc,
        "remediation.preflight",
        user.username,
        f"Pre-flight re-run for {p.key}: "
        + ("cleared" if pf.get("ok") else str(pf.get("error") or "failed")),
    )
    await session.commit()
    await publish("incident.updated", {"incident": inc.key})
    return to_out(p)


async def _decide(
    session: AsyncSession, key: str, user: Principal, decision: str, digest: str, reason: str, high: bool
) -> tuple[ActionProposal, Incident, dict[str, Any]]:
    p, inc = await _get(session, key)
    if p.status != "approval_pending":
        raise ConflictError(f"{key} is {p.status}, not awaiting approval")
    if inc.status != Status.APPROVAL_PENDING.value:
        raise ConflictError(f"{inc.key} is {inc.status}, not awaiting approval")
    if p.plan_thread is None:
        raise ConflictError(f"{key} has no remediation run waiting for it")
    if decision == "approved":
        need = APPROVAL_ROLE_FOR_TIER.get(p.risk_tier or "")
        if need is None:
            raise PermissionDenied(f"{p.risk_tier} actions cannot be approved")
        if not role_at_least(user.role, need):
            raise PermissionDenied(f"A {p.risk_tier} action needs the '{need.value}' role or higher")
        if p.risk_tier == "HIGH" and (not high or len(reason) < 10):
            raise ValidationFailed(
                "HIGH-risk actions need explicit authorisation and a reason of 10+ characters"
            )
        if p.approval_expires_at is None or p.approval_expires_at < utcnow():
            raise ConflictError("The approval window has expired; re-run pre-flight to refresh it")
    if not hmac.compare_digest(digest, action_digest(p)):
        raise ConflictError(
            "The action changed since you reviewed it (digest mismatch); reload and review again"
        )
    session.add(
        Approval(action_id=p.id, user_id=user.user_id, decision=decision, reason=reason, action_digest=digest)
    )
    p.status = "approved" if decision == "approved" else "rejected"
    others = (
        await session.execute(
            select(ActionProposal).where(
                ActionProposal.plan_thread == p.plan_thread, ActionProposal.id != p.id
            )
        )
    ).scalars()
    for o in others:
        if o.status in ("proposed", "approval_pending", "preflight_failed"):
            o.status = "not_selected"
    payload = {
        "decision": decision,
        "proposal": p.key,
        "user": user.username,
        "reason": reason,
        "approval": {"role": user.role, "user": user.username, "authorise_high": high, "reason": reason},
    }
    await service.record_event(
        session,
        inc,
        f"remediation.{decision}",
        user.username,
        f"{p.key} {p.action_type} {decision} by {user.username}" + (f": {reason}" if reason else ""),
        {"proposal": p.key, "digest": digest},
    )
    await append_audit(
        session,
        actor=user.username,
        action=f"action.{decision}",
        subject=f"{inc.key}/{p.key}",
        payload={
            "action": p.action_type,
            "target": p.target,
            "params": p.params,
            "digest": digest,
            "tier": p.risk_tier,
        },
    )
    return p, inc, payload


@router.post("/actions/{key}/approve", response_model=ActionOut, summary="Approve an action (digest-bound)")
async def approve(
    key: str,
    body: DecisionIn,
    session: AsyncSession = Depends(db_session),
    user: Principal = Depends(require_role(Role.RESPONDER)),
) -> ActionOut:
    p, inc, payload = await _decide(
        session, key, user, "approved", body.action_digest, body.reason, body.authorise_high
    )
    await session.commit()
    await enqueue_job("approval", {"incident": inc.key, "thread": p.plan_thread, "decision": payload})
    await publish("incident.updated", {"incident": inc.key})
    return to_out(p)


@router.post("/actions/{key}/reject", response_model=ActionOut, summary="Reject an action")
async def reject(
    key: str,
    body: RejectIn,
    digest: str | None = None,
    session: AsyncSession = Depends(db_session),
    user: Principal = Depends(require_role(Role.RESPONDER)),
) -> ActionOut:
    p0, _ = await _get(session, key)
    p, inc, payload = await _decide(
        session, key, user, "rejected", digest or action_digest(p0), body.reason, False
    )
    await session.commit()
    await enqueue_job("approval", {"incident": inc.key, "thread": p.plan_thread, "decision": payload})
    await publish("incident.updated", {"incident": inc.key})
    return to_out(p)


@router.post("/actions/{key}/rollback", response_model=ActionOut, summary="Roll back an executed action")
async def rollback(
    key: str,
    body: RejectIn,
    session: AsyncSession = Depends(db_session),
    user: Principal = Depends(require_role(Role.APPROVER)),
) -> ActionOut:
    p, inc = await _get(session, key)
    if p.executed_at is None or not p.rollback or "before" not in p.rollback:
        raise ConflictError(f"{key} has nothing to roll back")
    if (p.result or {}).get("rolled_back"):
        raise ConflictError(f"{key} was already rolled back")
    try:
        out = await WardenClient().rollback(
            {"proposal": p.key, "incident": inc.key, "target": p.target, "record": p.rollback}
        )
    except WardenError as e:
        raise UpstreamError(f"Warden refused the rollback: {e.detail}") from e
    p.result = {**(p.result or {}), "rolled_back": out}
    await service.record_event(
        session,
        inc,
        "remediation.rollback",
        user.username,
        f"{p.key} rolled back: {body.reason}",
        {"result": out},
    )
    await append_audit(
        session,
        actor=user.username,
        action="action.rollback",
        subject=f"{inc.key}/{p.key}",
        payload={"reason": body.reason, "result": out},
    )
    await session.commit()
    await publish("incident.updated", {"incident": inc.key})
    return to_out(p)


@router.get("/incidents/{key}/reports", response_model=list[ReportOut], summary="Incident reports")
async def reports(
    key: str, session: AsyncSession = Depends(db_session), _: Principal = Depends(current_principal)
) -> list[ReportOut]:
    inc = await service.get_incident(session, key)
    rows = (
        (
            await session.execute(
                select(IncidentReport)
                .where(IncidentReport.incident_id == inc.id)
                .order_by(IncidentReport.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return [ReportOut.model_validate(r) for r in rows]


@router.get("/system/warden", summary="Warden health and executor")
async def warden_health(_: Principal = Depends(current_principal)) -> dict[str, Any]:
    try:
        return {"reachable": True, **await WardenClient().health()}
    except WardenError as e:
        return {"reachable": False, "error": e.detail}
