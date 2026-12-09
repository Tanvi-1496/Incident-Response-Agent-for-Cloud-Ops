"""New evidence re-opens an escalated investigation (bounded); investigations wait for evidence to mature."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from aegis.core.config import get_settings
from aegis.db.models import Incident, IncidentEvent
from aegis.db.session import session_scope
from aegis.events.bus import JOBS_STREAM, get_redis
from aegis.incidents import service
from aegis.incidents.lifecycle import Status
from aegis.orchestration import worker
from tests.integration.test_investigation import _alert

pytestmark = pytest.mark.integration


async def _escalate() -> None:
    async with session_scope() as db:
        inc = (await db.execute(select(Incident))).scalar_one()
        if inc.status == Status.DETECTED.value:
            await service.transition(db, inc, Status.TRIAGED, actor="test")
        await service.transition(db, inc, Status.ESCALATED, actor="test", reason="inconclusive")


async def _jobs() -> list[dict[str, object]]:
    return [json.loads(f["payload"]) for _, f in await get_redis().xrange(JOBS_STREAM)]


async def test_new_alert_kind_reinvestigates_an_escalated_incident_at_most_twice(db: None) -> None:
    t0 = datetime.now(UTC) - timedelta(minutes=5)
    await _alert("AnomalousErrorRate", "inventory", "warning", t0)
    await _escalate()
    await _alert("AnomalousErrorRate", "inventory", "warning", t0)  # same kind: no new evidence
    async with session_scope() as db:
        assert (await db.execute(select(Incident.status))).scalar_one() == "escalated"
    await _alert("DatabasePoolSaturated", "inventory", "warning", t0)
    async with session_scope() as db:
        assert (await db.execute(select(Incident.status))).scalar_one() == "investigating"
    assert {"incident": "INC-0001", "rerun": True} in await _jobs()

    for name in ("HighLatencyP95", "HighErrorRate"):
        await _escalate()
        await _alert(name, "inventory", "warning", t0)
    async with session_scope() as db:
        # Second new kind re-investigated; the third did not (limit 2): a human decides from here.
        assert (await db.execute(select(Incident.status))).scalar_one() == "escalated"
        n = (
            await db.execute(select(func.count()).where(IncidentEvent.kind == "reinvestigation_auto"))
        ).scalar_one()
        assert n == 2


async def test_investigation_waits_for_the_evidence_window(db: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AEGIS_INVESTIGATION_SETTLE_S", "150")
    get_settings.cache_clear()
    waits: list[float] = []

    async def fake_sleep(s: float) -> None:
        waits.append(s)

    monkeypatch.setattr(worker.asyncio, "sleep", fake_sleep)
    await _alert("AnomalousErrorRate", "inventory", "warning", datetime.now(UTC) - timedelta(seconds=30))
    await worker._settle("INC-0001")
    assert waits and 110 < waits[0] <= 121
    waits.clear()
    await worker._settle("INC-0404")  # unknown incident: nothing to wait for
    assert waits == []
    get_settings.cache_clear()
