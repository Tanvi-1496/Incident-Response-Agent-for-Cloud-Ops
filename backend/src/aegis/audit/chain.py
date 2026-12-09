"""Tamper-evident audit log.

Each record stores ``prev_hash`` and ``hash = sha256(prev_hash || canonical_json(record))``. Appends are
serialised with a PostgreSQL transaction-scoped advisory lock, so concurrent writers (API, worker, Warden)
cannot fork the chain. ``verify_chain`` recomputes every hash and reports the first break.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from aegis.core.clock import utcnow
from aegis.core.hashing import canonical_json
from aegis.db.models import AuditRecord
from aegis.security.redaction import redact_obj

GENESIS = "0" * 64
_LOCK_KEY = 0xAE615  # arbitrary constant identifying the audit chain lock


def _digest(
    prev_hash: str, ts: datetime, actor: str, action: str, subject: str, payload: dict[str, Any]
) -> str:
    body = canonical_json(
        {"ts": ts.isoformat(), "actor": actor, "action": action, "subject": subject, "payload": payload}
    )
    return hashlib.sha256((prev_hash + body).encode()).hexdigest()


async def append_audit(
    session: AsyncSession, *, actor: str, action: str, subject: str, payload: dict[str, Any] | None = None
) -> AuditRecord:
    await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})
    last = (await session.execute(select(AuditRecord.hash).order_by(AuditRecord.id.desc()).limit(1))).scalar()
    prev = last or GENESIS
    ts = utcnow()
    clean = redact_obj(payload or {})
    rec = AuditRecord(
        ts=ts,
        actor=actor,
        action=action,
        subject=subject,
        payload=clean,
        prev_hash=prev,
        hash=_digest(prev, ts, actor, action, subject, clean),
    )
    session.add(rec)
    await session.flush()
    return rec


@dataclass
class ChainReport:
    ok: bool
    records: int
    first_break_id: int | None = None
    reason: str | None = None
    head: str | None = None


async def verify_chain(session: AsyncSession, batch: int = 1000) -> ChainReport:
    prev = GENESIS
    count = 0
    last_id = 0
    while True:
        rows = (
            (
                await session.execute(
                    select(AuditRecord).where(AuditRecord.id > last_id).order_by(AuditRecord.id).limit(batch)
                )
            )
            .scalars()
            .all()
        )
        if not rows:
            break
        for r in rows:
            count += 1
            if r.prev_hash != prev:
                return ChainReport(False, count, r.id, "prev_hash does not match previous record")
            expected = _digest(prev, r.ts, r.actor, r.action, r.subject, r.payload)
            if expected != r.hash:
                return ChainReport(False, count, r.id, "record content does not match its hash")
            prev = r.hash
            last_id = r.id
    return ChainReport(True, count, head=prev if count else None)
