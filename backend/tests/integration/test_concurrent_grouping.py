"""Concurrent alerts for one service group into one incident (regression from the live demonstration)."""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import func, select

from aegis.core.clock import utcnow
from aegis.db.models import Alert, Incident
from aegis.db.session import session_scope
from aegis.incidents.schemas import AlertEvent
from aegis.incidents.service import ingest_alert

pytestmark = pytest.mark.integration


async def _ingest(alertname: str, service: str) -> bool:
    async with session_scope() as s:
        _, created, _ = await ingest_alert(
            s,
            AlertEvent(
                source="alertmanager",
                alertname=alertname,
                severity="sev2",
                service=service,
                namespace="meridian",
                starts_at=utcnow(),
            ),
        )
        await asyncio.sleep(0.05)  # hold the transaction open, as a real request does while it commits
        return created


async def test_concurrent_alerts_for_one_service_open_one_incident(db: None) -> None:
    # Live run 5: Alertmanager posted three alert groups for inventory at once; three incidents opened.
    names = ["InventoryLatencyHigh", "HighErrorRate", "DatabasePoolSaturated"]
    created = await asyncio.gather(*(_ingest(n, "inventory") for n in names))
    async with session_scope() as s:
        incidents = (await s.execute(select(func.count()).select_from(Incident))).scalar_one()
        grouped = (
            await s.execute(select(func.count()).select_from(Alert).where(Alert.incident_id.is_not(None)))
        ).scalar_one()
    assert sorted(created) == [False, False, True]
    assert incidents == 1 and grouped == 3


async def test_other_services_are_not_serialised_into_one(db: None) -> None:
    await asyncio.gather(_ingest("HighErrorRate", "inventory"), _ingest("HighErrorRate", "orders"))
    async with session_scope() as s:
        assert (await s.execute(select(func.count()).select_from(Incident))).scalar_one() == 2
