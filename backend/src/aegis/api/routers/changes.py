"""Change log: read it, and let CI/CD (signed webhook) or a responder record a change. Every write is audited."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from aegis.api.deps import Principal, current_principal, db_session, require_role
from aegis.audit.chain import append_audit
from aegis.changes.service import as_dict, list_changes, record_change
from aegis.core.clock import utcnow
from aegis.core.errors import AuthenticationError, ValidationFailed
from aegis.security import webhook
from aegis.security.rbac import Role

router = APIRouter(prefix="/api/v1/changes", tags=["changes"])
MAX_BODY = 16_384
NAME = r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,127}$"


class ChangeOut(BaseModel):
    ts: datetime
    kind: str
    namespace: str
    target: str
    revision: str | None
    summary: str
    details: dict[str, Any]
    source: str


class ChangeIn(BaseModel):
    """A change from outside AEGIS. ``id`` makes retries idempotent (e.g. the CI run id)."""

    id: str = Field(min_length=1, max_length=96, pattern=r"^[A-Za-z0-9_.:\-]+$")
    kind: Literal["deployment", "config", "scale", "image"]
    target: str = Field(pattern=NAME)
    namespace: str = Field(default="meridian", pattern=NAME)
    revision: str | None = Field(default=None, max_length=64)
    summary: str = Field(min_length=3, max_length=500)
    ts: datetime | None = None
    details: dict[str, Any] = Field(default_factory=dict)

    @field_validator("details")
    @classmethod
    def _small(cls, v: dict[str, Any]) -> dict[str, Any]:
        if len(str(v)) > 4000:
            raise ValueError("details too large")
        return v

    @field_validator("ts")
    @classmethod
    def _not_future(cls, v: datetime | None) -> datetime | None:
        if v is not None and v > utcnow() + timedelta(minutes=5):
            raise ValueError("ts is in the future")
        return v


class Recorded(BaseModel):
    recorded: bool  # False when this id was already recorded (idempotent retry)


async def _record(session: AsyncSession, body: ChangeIn, source: str, actor: str) -> Recorded:
    ok = await record_change(
        session,
        ts=body.ts or utcnow(),
        kind=body.kind,
        target=body.target,
        namespace=body.namespace,
        revision=body.revision,
        summary=body.summary,
        details=body.details,
        source=source,
        dedup_key=f"{source}:{body.id}",
    )
    if ok:
        await append_audit(
            session,
            actor=actor,
            action="change.recorded",
            subject=body.target,
            payload={"kind": body.kind, "revision": body.revision, "source": source, "id": body.id},
        )
    await session.commit()
    return Recorded(recorded=ok)


@router.get("", response_model=list[ChangeOut], summary="Recorded changes, newest first")
async def changes(
    hours: int = Query(default=24, ge=1, le=24 * 30),
    service: str | None = Query(default=None, pattern=NAME),
    kind: str | None = Query(default=None, pattern=r"^[a-z]{1,16}$"),
    session: AsyncSession = Depends(db_session),
    _: Principal = Depends(current_principal),
) -> list[ChangeOut]:
    rows = await list_changes(session, utcnow() - timedelta(hours=hours), service=service, kind=kind)
    return [ChangeOut(**as_dict(c)) for c in rows]


@router.post("", response_model=Recorded, summary="Record a change by hand (responder)")
async def record_manual(
    body: ChangeIn,
    session: AsyncSession = Depends(db_session),
    p: Principal = Depends(require_role(Role.RESPONDER)),
) -> Recorded:
    return await _record(session, body, "manual", p.username)


@router.post("/webhook", response_model=Recorded, summary="Change webhook for CI/CD (HMAC or bearer secret)")
async def record_webhook(
    request: Request,
    session: AsyncSession = Depends(db_session),
    x_aegis_signature: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> Recorded:
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise ValidationFailed("Payload too large")
    bearer = authorization.split(" ", 1)[1] if authorization and " " in authorization else None
    if not webhook.verify(raw, x_aegis_signature, bearer):
        raise AuthenticationError("Webhook signature invalid")
    body = ChangeIn.model_validate_json(raw)
    return await _record(session, body, "webhook", "ci-webhook")
