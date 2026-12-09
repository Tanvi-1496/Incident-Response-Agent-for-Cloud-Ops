"""Sentinel end to end: telemetry → detectors → the real ingestion path → incident → resolution."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
import pytest
from sqlalchemy import select

from aegis.db.models import Alert, Incident
from aegis.db.session import session_scope
from aegis.events.bus import get_redis
from aegis.sentinel.service import STATE_KEY, run_cycle
from aegis.telemetry.catalogue import QueryTemplate
from aegis.telemetry.reference import load as load_reference

pytestmark = pytest.mark.integration
T0 = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


class FakeTelemetry:
    """orders' error ratio jumps from ~0.5% to 25% at T0 + 80 min and recovers at T0 + 110 min."""

    name = "fake"

    def __init__(self) -> None:
        rng = np.random.default_rng(11)
        self.ts = [T0.timestamp() + 15 * i for i in range(720)]
        self.err = 0.005 + rng.normal(0, 0.0005, 720)
        self.err[320:440] = 0.25
        self.flat = 0.2 + rng.normal(0, 0.005, 720)

    async def fetch(
        self,
        t: QueryTemplate,
        query: str,
        params: dict[str, str],
        start: datetime,
        end: datetime,
        step_s: int,
    ) -> dict[str, Any]:
        if t.name == "service_inventory":
            return {
                "type": "series",
                "series": [{"labels": {"service": "orders", "namespace": "meridian"}, "points": []}],
            }
        values = self.err if t.name == "error_ratio" else self.flat
        pts = [
            [ts, float(v)]
            for ts, v in zip(self.ts, values, strict=True)
            if start.timestamp() <= ts <= end.timestamp()
        ]
        return {"type": "series", "series": [{"labels": {"service": params["service"]}, "points": pts}]}


async def test_sentinel_opens_and_resolves_an_incident(db: None) -> None:
    tel = FakeTelemetry()
    quiet = await run_cycle(tel, now=T0 + timedelta(minutes=79))
    assert quiet["services"] == 1 and quiet["anomalies"] == [] and quiet["errors"] == []
    # A quiet service gets a stored reference baseline per watched signal (used when incidents run back to back).
    assert "orders:error_ratio" in quiet["references"]
    ref = await load_reference(get_redis(), "orders", "error_ratio")
    assert ref is not None and ref.n == 240 and ref.median == pytest.approx(0.005, abs=0.0005)

    hit = await run_cycle(tel, now=T0 + timedelta(minutes=81))
    assert [a["field"] for a in hit["anomalies"]] == ["orders:error_ratio"]
    key = hit["anomalies"][0]["incident"]
    async with session_scope() as s:
        inc = (await s.execute(select(Incident).where(Incident.key == key))).scalar_one()
        alert = (await s.execute(select(Alert).where(Alert.incident_id == inc.id))).scalar_one()
    assert inc.service == "orders" and alert.source == "sentinel" and alert.alertname == "AnomalousErrorRate"
    assert alert.starts_at.replace(tzinfo=UTC) == T0 + timedelta(minutes=80)  # onset, not detection time
    assert "25.0%" in alert.annotations["summary"]
    jobs = await get_redis().xrange("aegis:jobs")
    assert any(f.get("kind") == "investigate" for _, f in jobs)

    # 25 minutes into the fault the adaptive detectors have absorbed it; the incident must stay open.
    mid = await run_cycle(tel, now=T0 + timedelta(minutes=105))
    assert mid["resolved"] == [] and mid["anomalies"] == []
    assert await get_redis().hget(STATE_KEY, "orders:error_ratio")

    # Recovered at 110 min; resolved once it has been normal for sentinel_resolve_after_s (5 min).
    await run_cycle(tel, now=T0 + timedelta(minutes=109))  # last minute of the fault
    early = await run_cycle(tel, now=T0 + timedelta(minutes=112))
    assert early["resolved"] == []  # normal for 3 minutes only
    done = await run_cycle(tel, now=T0 + timedelta(minutes=115))
    assert done["resolved"] == ["orders:error_ratio"]
    async with session_scope() as s:
        statuses = list((await s.execute(select(Alert.status).where(Alert.source == "sentinel"))).scalars())
    assert "resolved" in statuses
