from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aegis.api.deps import Principal, db_session, require_role
from aegis.audit.chain import ChainReport, verify_chain
from aegis.db.models import AuditRecord
from aegis.security.rbac import Role

router = APIRouter(prefix="/api/v1/audit", tags=["audit"])


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    ts: datetime
    actor: str
    action: str
    subject: str
    payload: dict[str, Any]
    prev_hash: str
    hash: str


class ChainOut(BaseModel):
    ok: bool
    records: int
    first_break_id: int | None
    reason: str | None
    head: str | None


@router.get("", response_model=list[AuditOut], summary="Audit records, newest first")
async def list_audit(
    subject: str | None = None,
    action: str | None = None,
    limit: int = Query(default=100, ge=1, le=1000),
    session: AsyncSession = Depends(db_session),
    _: Principal = Depends(require_role(Role.RESPONDER)),
) -> list[AuditOut]:
    stmt = select(AuditRecord)
    if subject:
        stmt = stmt.where(AuditRecord.subject == subject)
    if action:
        stmt = stmt.where(AuditRecord.action == action)
    rows = (await session.execute(stmt.order_by(AuditRecord.id.desc()).limit(limit))).scalars().all()
    return [AuditOut.model_validate(r) for r in rows]


@router.get("/verify", response_model=ChainOut, summary="Recompute the hash chain and report the first break")
async def verify(
    session: AsyncSession = Depends(db_session), _: Principal = Depends(require_role(Role.RESPONDER))
) -> ChainOut:
    rep: ChainReport = await verify_chain(session)
    return ChainOut(**rep.__dict__)
