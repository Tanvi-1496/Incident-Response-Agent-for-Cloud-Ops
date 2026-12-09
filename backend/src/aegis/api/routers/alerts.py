"""Alert ingestion: Alertmanager webhook (HMAC or shared bearer secret) and manual alerts."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from aegis.api.deps import Principal, db_session, require_role
from aegis.core.clock import utcnow
from aegis.core.errors import AuthenticationError, ValidationFailed
from aegis.events.bus import enqueue_job
from aegis.incidents.normalise import from_alertmanager
from aegis.incidents.schemas import AlertEvent, AlertmanagerPayload, ManualAlertIn
from aegis.incidents.service import ingest_alert
from aegis.security import webhook
from aegis.security.rbac import Role

router = APIRouter(prefix="/api/v1/alerts", tags=["alerts"])

MAX_BODY = 1_000_000


class IngestResult(BaseModel):
    received: int
    incidents_created: list[str]
    incidents_updated: list[str]


async def _ingest(session: AsyncSession, alerts: list[AlertEvent]) -> IngestResult:
    created: list[str] = []
    updated: list[str] = []
    again: list[str] = []
    for a in alerts:
        inc, is_new, reinvestigate = await ingest_alert(session, a)
        if inc is None:
            continue
        (created if is_new else updated).append(inc.key)
        if reinvestigate:
            again.append(inc.key)
    await session.commit()
    for key in created:
        await enqueue_job("investigate", {"incident": key})
    for key in again:
        await enqueue_job("investigate", {"incident": key, "rerun": True})
    return IngestResult(
        received=len(alerts), incidents_created=created, incidents_updated=sorted(set(updated))
    )


@router.post("/alertmanager", response_model=IngestResult, summary="Alertmanager webhook receiver")
async def alertmanager_webhook(
    request: Request,
    session: AsyncSession = Depends(db_session),
    x_aegis_signature: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> IngestResult:
    body = await request.body()
    if len(body) > MAX_BODY:
        raise ValidationFailed("Payload too large")
    bearer = authorization.split(" ", 1)[1] if authorization and " " in authorization else None
    if not webhook.verify(body, x_aegis_signature, bearer):
        raise AuthenticationError("Webhook signature invalid")
    payload = AlertmanagerPayload.model_validate_json(body)
    return await _ingest(session, from_alertmanager(payload))


@router.post("/manual", response_model=IngestResult, summary="Raise an alert by hand")
async def manual_alert(
    body: ManualAlertIn,
    session: AsyncSession = Depends(db_session),
    p: Principal = Depends(require_role(Role.RESPONDER)),
) -> IngestResult:
    alert = AlertEvent(
        source="manual",
        alertname=body.alertname,
        severity=body.severity,
        service=body.service,
        namespace=body.namespace,
        labels={"service": body.service, "raised_by": p.username},
        annotations={"summary": body.summary} if body.summary else {},
        starts_at=utcnow(),
    )
    return await _ingest(session, [alert])
