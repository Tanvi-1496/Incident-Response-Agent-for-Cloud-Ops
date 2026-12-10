"""SLO early warnings: a slow burn raises SLOBudgetBurn through the real ingestion path; recovery resolves it."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select

from aegis.db.models import Alert, Incident
from aegis.db.session import session_scope
from aegis.events.bus import get_redis
from aegis.sentinel.service import SLO_STATE_KEY, slo_cycle
from aegis.telemetry.catalogue import QueryTemplate

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


class Burning:
    """gateway: 1% errors (burn 2); orders: clean. After ``healed_at`` gateway is clean too."""

    name = "fake"

    def __init__(self) -> None:
        self.healed_at: float | None = None

    async def fetch(
        self,
        t: QueryTemplate,
        query: str,
        params: dict[str, str],
        start: datetime,
        end: datetime,
        step_s: int,
    ) -> dict[str, Any]:
        def value(x: float) -> float:
            if t.name != "error_ratio":
                return 2.0
            burning = params["service"] == "gateway" and (self.healed_at is None or x < self.healed_at)
            return 0.01 if burning else 0.0005

        ts = range(int(start.timestamp()), int(end.timestamp()) + 1, step_s)
        return {
            "type": "series",
            "series": [{"labels": params, "points": [[float(x), value(x)] for x in ts]}],
        }


async def _cycle(tel: Burning, now: datetime) -> dict[str, Any]:
    await get_redis().delete("aegis:slo:scan")  # the throttle is wall-clock; tests step time explicitly
    summary: dict[str, Any] = {"errors": []}
    await slo_cycle(tel, now, summary)  # type: ignore[arg-type]
    return summary


async def test_slow_burn_raises_once_and_resolves(db: None) -> None:
    tel = Burning()
    first = await _cycle(tel, NOW)
    assert first["slo"] == [{"slo": "gateway-availability", "level": "ticket"}] and first["errors"] == []
    again = await _cycle(tel, NOW + timedelta(minutes=5))
    assert "slo" not in again  # raised once, not every cycle
    async with session_scope() as s:
        alert = (await s.execute(select(Alert).where(Alert.alertname == "SLOBudgetBurn"))).scalar_one()
        inc = await s.get(Incident, alert.incident_id)
    assert alert.service == "gateway" and alert.severity == "sev3" and alert.source == "sentinel"
    assert "exhausted in ~" in alert.annotations["summary"] and inc is not None and inc.service == "gateway"

    tel.healed_at = (
        NOW + timedelta(minutes=5)
    ).timestamp()  # the last 3 days still contain the burn; the short windows clear first
    await _cycle(tel, NOW + timedelta(minutes=10))
    assert await get_redis().hget(SLO_STATE_KEY, "gateway-availability") is not None  # 3d/6h still burning
    await _cycle(tel, NOW + timedelta(days=4))
    assert await get_redis().hget(SLO_STATE_KEY, "gateway-availability") is None
    async with session_scope() as s:
        states = sorted(
            a.status
            for a in (await s.execute(select(Alert).where(Alert.alertname == "SLOBudgetBurn"))).scalars()
        )
    assert states == ["firing", "resolved"]


async def test_slo_api_requires_auth_and_reports_unavailable_telemetry(
    db: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aegis.api.routers import slo as slo_router
    from aegis.slo import forecast
    from aegis.telemetry.backends import TelemetryUnavailable
    from tests.integration.helpers import client, login, make_user

    await make_user("viewer1", "viewer")
    tel = Burning()
    monkeypatch.setattr(slo_router, "evaluate_all", lambda now: forecast.evaluate_all(NOW, tel))  # type: ignore[arg-type]
    async with client() as c:
        assert (await c.get("/api/v1/slo")).status_code == 401
        h = await login(c, "viewer1")
        rows = {r["slo"]: r for r in (await c.get("/api/v1/slo", headers=h)).json()}
        assert (
            rows["gateway-availability"]["level"] == "ticket" and rows["orders-availability"]["level"] == "ok"
        )
        assert (
            rows["gateway-availability"]["burn"]["3d"] == pytest.approx(2.0)
            and rows["gateway-availability"]["description"]
        )
        assert (await c.get("/api/v1/slo/windows", headers=h)).json()[0] == "5m"

        async def down(now: datetime) -> list[dict[str, Any]]:
            raise TelemetryUnavailable("prometheus refused")

        monkeypatch.setattr(slo_router, "evaluate_all", down)
        r = await c.get("/api/v1/slo", headers=h)
        assert r.status_code == 503 and "unavailable" in r.json()["error"]["message"]
