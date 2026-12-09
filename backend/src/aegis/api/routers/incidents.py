from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from aegis.api.deps import Principal, current_principal, db_session, require_role
from aegis.audit.chain import append_audit
from aegis.core.config import get_settings
from aegis.db.models import Alert, Incident, IncidentEvent, OperatorFeedback
from aegis.events.bus import enqueue_job, publish
from aegis.incidents import service
from aegis.incidents.lifecycle import OPEN_STATES, Status
from aegis.incidents.schemas import (
    AlertOut,
    FeedbackIn,
    IncidentEventOut,
    IncidentOut,
    Page,
    TransitionIn,
)
from aegis.security.rbac import Role

router = APIRouter(prefix="/api/v1/incidents", tags=["incidents"])


def to_out(inc: Incident) -> IncidentOut:
    out = IncidentOut.model_validate(inc)
    out.budget_tokens = get_settings().budget_for(inc.severity)
    return out


@router.get("", response_model=Page[IncidentOut], summary="List incidents")
async def list_incidents(
    status: list[str] | None = Query(default=None),
    state: Literal["open", "closed", "all"] = "all",
    severity: list[str] | None = Query(default=None),
    service_name: str | None = Query(default=None, alias="service"),
    fault_class: str | None = Query(default=None, max_length=64),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(db_session),
    _: Principal = Depends(current_principal),
) -> Page[IncidentOut]:
    stmt = select(Incident)
    if status:
        stmt = stmt.where(Incident.status.in_(status))
    if state == "open":
        stmt = stmt.where(Incident.status.in_([s.value for s in OPEN_STATES]))
    elif state == "closed":
        stmt = stmt.where(Incident.status.in_([Status.RESOLVED.value, Status.SUPPRESSED.value]))
    if severity:
        stmt = stmt.where(Incident.severity.in_(severity))
    if service_name:
        stmt = stmt.where(Incident.service == service_name)
    if fault_class:
        stmt = stmt.where(Incident.fault_class == fault_class)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(
            or_(Incident.title.ilike(like), Incident.key.ilike(like), Incident.summary.ilike(like))
        )
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (
        (await session.execute(stmt.order_by(Incident.detected_at.desc()).limit(limit).offset(offset)))
        .scalars()
        .all()
    )
    return Page(items=[to_out(r) for r in rows], total=total)


@router.get("/{key}", response_model=IncidentOut, summary="Get one incident")
async def get_incident(
    key: str, session: AsyncSession = Depends(db_session), _: Principal = Depends(current_principal)
) -> IncidentOut:
    return to_out(await service.get_incident(session, key))


@router.get("/{key}/events", response_model=list[IncidentEventOut], summary="Incident timeline")
async def incident_events(
    key: str,
    after: int = Query(default=0, ge=0),
    limit: int = Query(default=1000, ge=1, le=5000),
    session: AsyncSession = Depends(db_session),
    _: Principal = Depends(current_principal),
) -> list[IncidentEventOut]:
    inc = await service.get_incident(session, key)
    rows = (
        (
            await session.execute(
                select(IncidentEvent)
                .where(IncidentEvent.incident_id == inc.id, IncidentEvent.id > after)
                .order_by(IncidentEvent.id)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return [IncidentEventOut.model_validate(r) for r in rows]


@router.get("/{key}/alerts", response_model=list[AlertOut], summary="Alerts grouped into this incident")
async def incident_alerts(
    key: str, session: AsyncSession = Depends(db_session), _: Principal = Depends(current_principal)
) -> list[AlertOut]:
    inc = await service.get_incident(session, key)
    rows = (
        (await session.execute(select(Alert).where(Alert.incident_id == inc.id).order_by(Alert.received_at)))
        .scalars()
        .all()
    )
    return [AlertOut.model_validate(r) for r in rows]


@router.post("/{key}/acknowledge", response_model=IncidentOut, summary="Take ownership (records MTTA)")
async def acknowledge(
    key: str,
    session: AsyncSession = Depends(db_session),
    p: Principal = Depends(require_role(Role.RESPONDER)),
) -> IncidentOut:
    inc = await service.get_incident(session, key)
    await service.acknowledge(session, inc, p.user_id, p.username)
    await session.commit()
    inc = await service.get_incident(session, key)
    await session.refresh(inc, ["owner"])
    return to_out(inc)


@router.post("/{key}/transition", response_model=IncidentOut, summary="Manually move the incident")
async def manual_transition(
    key: str,
    body: TransitionIn,
    session: AsyncSession = Depends(db_session),
    p: Principal = Depends(require_role(Role.RESPONDER)),
) -> IncidentOut:
    inc = await service.get_incident(session, key)
    await service.transition(session, inc, body.to, actor=p.username, reason=body.reason)
    return to_out(inc)


@router.post("/{key}/investigate", response_model=IncidentOut, summary="(Re-)run the AI investigation")
async def rerun_investigation(
    key: str,
    session: AsyncSession = Depends(db_session),
    p: Principal = Depends(require_role(Role.RESPONDER)),
) -> IncidentOut:
    inc = await service.get_incident(session, key)
    if inc.status in (Status.ESCALATED.value, Status.FAILED.value, Status.REOPENED.value):
        await service.transition(
            session, inc, Status.INVESTIGATING, actor=p.username, reason="re-run requested"
        )
    await service.record_event(
        session, inc, "investigation_requested", p.username, "Investigation (re-)run requested"
    )
    await session.commit()
    await enqueue_job("investigate", {"incident": inc.key, "rerun": True})
    return to_out(inc)


@router.post("/{key}/feedback", status_code=201, summary="Operator agreement or dissent")
async def feedback(
    key: str,
    body: FeedbackIn,
    session: AsyncSession = Depends(db_session),
    p: Principal = Depends(require_role(Role.RESPONDER)),
) -> dict[str, str]:
    inc = await service.get_incident(session, key)
    fb = OperatorFeedback(
        incident_id=inc.id,
        target_type=body.target_type,
        target_id=body.target_id,
        verdict=body.verdict,
        reason=body.reason,
        user_id=p.user_id,
    )
    session.add(fb)
    await service.record_event(
        session,
        inc,
        "operator_feedback",
        p.username,
        f"{body.verdict} on {body.target_type}: {body.reason[:200]}",
        {
            "target_type": body.target_type,
            "target_id": str(body.target_id) if body.target_id else None,
            "verdict": body.verdict,
        },
    )
    await append_audit(
        session,
        actor=p.username,
        action="incident.feedback",
        subject=inc.key,
        payload={"verdict": body.verdict, "target_type": body.target_type},
    )
    await session.commit()
    if body.verdict == "confirm_root_cause":
        await enqueue_job("memorise", {"incident": inc.key, "user_id": str(p.user_id)})
    await publish("incident.updated", {"incident": inc.key})
    return {"status": "recorded"}
