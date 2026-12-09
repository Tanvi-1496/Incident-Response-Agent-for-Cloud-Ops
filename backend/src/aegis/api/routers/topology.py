"""Service topology (from traces) and an incident's blast radius."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aegis.api.deps import Principal, current_principal, db_session, require_role
from aegis.audit.chain import append_audit
from aegis.core.errors import NotFoundError, UpstreamError
from aegis.db.models import Alert, Incident
from aegis.incidents import service as incidents
from aegis.incidents.lifecycle import OPEN_STATES
from aegis.security.rbac import Role
from aegis.topology import service as topo

router = APIRouter(prefix="/api/v1", tags=["topology"])


class ServiceState(BaseModel):
    service: str
    open_incidents: list[dict[str, Any]]


class TopologyOut(BaseModel):
    captured_at: datetime
    source: str
    services: list[ServiceState]
    edges: list[dict[str, Any]]


class Impacted(BaseModel):
    service: str
    hops: int
    alerts: list[str]  # alert names on this service attached to the incident
    open_incidents: list[str]  # other open incidents on this service


class BlastRadius(BaseModel):
    incident: str
    service: str | None
    captured_at: datetime | None
    dependants: list[Impacted]  # who calls the service: where symptoms appear
    dependencies: list[Impacted]  # what the service calls: candidate upstream causes


async def _open_by_service(session: AsyncSession) -> dict[str, list[Incident]]:
    rows = (
        (await session.execute(select(Incident).where(Incident.status.in_([s.value for s in OPEN_STATES]))))
        .scalars()
        .all()
    )
    out: dict[str, list[Incident]] = {}
    for i in rows:
        if i.service:
            out.setdefault(i.service, []).append(i)
    return out


@router.get(
    "/topology", response_model=TopologyOut, summary="Latest service dependency graph, with open incidents"
)
async def get_topology(
    session: AsyncSession = Depends(db_session), _: Principal = Depends(current_principal)
) -> TopologyOut:
    got = await topo.latest(session)
    if got is None:
        raise NotFoundError("No topology snapshot yet: it is built from traces (Jaeger) every few minutes")
    t, snap = got
    by_svc = await _open_by_service(session)
    return TopologyOut(
        captured_at=snap.ts,
        source=snap.source,
        services=[
            ServiceState(
                service=s,
                open_incidents=[
                    {"key": i.key, "status": i.status, "severity": i.severity, "title": i.title}
                    for i in by_svc.get(s, [])
                ],
            )
            for s in t.services()
        ],
        edges=t.to_dict()["edges"],
    )


@router.post("/topology/refresh", response_model=TopologyOut, summary="Rebuild the topology from traces now")
async def refresh_topology(
    session: AsyncSession = Depends(db_session), p: Principal = Depends(require_role(Role.RESPONDER))
) -> TopologyOut:
    snap = await topo.refresh(session)
    if snap is None:
        raise UpstreamError("Could not build a topology: Jaeger unreachable or no traces in the last hour")
    await append_audit(
        session,
        actor=p.username,
        action="topology.refresh",
        subject="topology",
        payload={"edges": len(snap.graph["edges"])},
    )
    await session.commit()
    return await get_topology(session, p)


@router.get(
    "/incidents/{key}/blast-radius", response_model=BlastRadius, summary="Who is affected, and what it calls"
)
async def blast_radius(
    key: str, session: AsyncSession = Depends(db_session), _: Principal = Depends(current_principal)
) -> BlastRadius:
    inc = await incidents.get_incident(session, key)
    got = await topo.latest(session)
    if got is None or not inc.service:
        return BlastRadius(
            incident=inc.key, service=inc.service, captured_at=None, dependants=[], dependencies=[]
        )
    t, snap = got
    alerts = (
        await session.execute(select(Alert.service, Alert.alertname).where(Alert.incident_id == inc.id))
    ).all()
    by_svc = await _open_by_service(session)

    def impacted(hops: dict[str, int]) -> list[Impacted]:
        return [
            Impacted(
                service=s,
                hops=h,
                alerts=sorted({a.alertname for a in alerts if a.service == s}),
                open_incidents=[i.key for i in by_svc.get(s, []) if i.id != inc.id],
            )
            for s, h in sorted(hops.items(), key=lambda kv: (kv[1], kv[0]))
        ]

    return BlastRadius(
        incident=inc.key,
        service=inc.service,
        captured_at=snap.ts,
        dependants=impacted(t.dependants(inc.service)),
        dependencies=impacted(t.dependencies(inc.service)),
    )
