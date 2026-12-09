"""Command Center analytics are computed from stored records; empty windows report nulls, not zeros."""

from __future__ import annotations

from datetime import timedelta

import pytest

from aegis.api.routers.analytics import duration
from aegis.core.clock import utcnow
from aegis.db.models import ActionProposal, AgentRun, Incident
from aegis.db.session import session_scope
from tests.integration.helpers import client, login, make_user

pytestmark = pytest.mark.integration


def _incident(key: str, status: str, **kw: object) -> Incident:
    return Incident(
        key=key,
        title=f"{key} title",
        status=status,
        severity=kw.pop("severity", "sev2"),
        service="inventory",
        mode="demo",
        fingerprint=key,
        **kw,
    )


async def test_empty_window_reports_nulls(db: None) -> None:
    await make_user("vic", "viewer")
    async with client() as c:
        s = (await c.get("/api/v1/analytics/summary?days=3", headers=await login(c, "vic"))).json()
    assert s["detected"] == 0 and s["open_total"] == 0
    assert s["mttr"] == {"n": 0, "median_s": None, "p90_s": None}
    assert s["root_cause_rate"] is None
    assert [d["detected"] for d in s["daily"]] == [0, 0, 0]


async def test_summary_from_stored_records(db: None) -> None:
    await make_user("vic", "viewer")
    now = utcnow()
    async with session_scope() as s:
        a = _incident(
            "INC-0001",
            "resolved",
            fault_class="db_pool_exhaustion",
            detected_at=now - timedelta(minutes=30),
            acknowledged_at=now - timedelta(minutes=28),
            resolved_at=now - timedelta(minutes=20),
            fault_started_at=now - timedelta(minutes=34),
        )
        b = _incident("INC-0002", "escalated", severity="sev1", detected_at=now - timedelta(minutes=10))
        old = _incident(
            "INC-0003", "resolved", detected_at=now - timedelta(days=30), resolved_at=now - timedelta(days=29)
        )
        s.add_all([a, b, old])
        await s.flush()
        s.add(
            ActionProposal(
                key="ACT-0001",
                incident_id=a.id,
                action_type="rollout_restart",
                target={},
                params={},
                rationale="",
                expected_benefit="",
                side_effects="",
                evidence=[],
                rank=1,
                status="verified",
                result={"verification": {"outcome": "verified"}},
            )
        )
        s.add_all(
            [
                AgentRun(
                    incident_id=a.id,
                    agent="rca",
                    status="succeeded",
                    started_at=now - timedelta(seconds=5),
                    ended_at=now - timedelta(seconds=3),
                    tokens_in=100,
                    tokens_out=50,
                    provider="gemini",
                ),
                AgentRun(
                    incident_id=b.id,
                    agent="rca",
                    status="failed",
                    started_at=now - timedelta(seconds=9),
                    ended_at=now - timedelta(seconds=8),
                    provider="heuristic",
                ),
            ]
        )

    async with client() as c:
        r = (await c.get("/api/v1/analytics/summary?days=7", headers=await login(c, "vic"))).json()

    assert r["detected"] == 2  # INC-0003 is outside the window
    assert r["open_total"] == 1 and r["open_by_severity"] == {"sev1": 1}
    assert r["resolved"] == 1 and r["escalated"] == 1
    assert r["mtta"]["n"] == 1 and r["mtta"]["median_s"] == pytest.approx(120, abs=1)
    assert r["mttr"]["median_s"] == pytest.approx(600, abs=1)
    assert r["time_to_detect"]["median_s"] == pytest.approx(240, abs=1)
    assert r["root_cause_rate"] == 0.5  # one of two investigated incidents named a root cause
    assert r["verification"] == {"verified": 1} and r["actions_by_status"] == {"verified": 1}
    (rca,) = r["agents"]
    assert rca["runs"] == 2 and rca["failed"] == 1 and rca["tokens"] == 150
    assert rca["providers"] == {"gemini": 1, "heuristic": 1}
    assert sum(d["detected"] for d in r["daily"]) == 2


def test_duration_percentiles() -> None:
    d = duration([10.0, 20.0, 30.0, 40.0, 100.0])
    assert d.n == 5 and d.median_s == 30.0 and d.p90_s == 100.0  # nearest rank
