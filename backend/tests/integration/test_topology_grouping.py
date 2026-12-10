"""Topology-aware grouping: symptoms on dependant services join the incident on the service they depend on."""

from __future__ import annotations

from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select

from aegis.core.clock import utcnow
from aegis.db.models import Alert, Incident, IncidentEvent, TopologySnapshot
from aegis.db.session import session_scope
from aegis.incidents.schemas import AlertEvent
from aegis.incidents.service import ingest_alert
from aegis.topology import service as topo
from aegis.topology.graph import Topology

pytestmark = pytest.mark.integration

LIVE = [
    {"parent": "gateway", "child": "orders", "callCount": 2076},
    {"parent": "orders", "child": "inventory", "callCount": 2075},
    {"parent": "orders", "child": "payments", "callCount": 2043},
]


async def _snapshot(age: timedelta = timedelta(0)) -> None:
    async with session_scope() as s:
        s.add(TopologySnapshot(source="jaeger", graph=Topology.from_pairs(LIVE).to_dict(), ts=utcnow() - age))


async def _alert(service: str, name: str) -> tuple[Incident | None, bool]:
    async with session_scope() as s:
        inc, created, _ = await ingest_alert(
            s,
            AlertEvent(
                source="alertmanager",
                alertname=name,
                service=service,
                namespace="meridian",
                starts_at=utcnow(),
            ),
        )
        return inc, created


async def test_dependant_symptoms_join_the_dependency_incident(db: None) -> None:
    await _snapshot()
    inv, created = await _alert("inventory", "DatabasePoolSaturated")
    assert created and inv is not None
    for svc, name in (("orders", "AnomalousPoolUtilisation"), ("gateway", "UpstreamErrors")):
        joined, created = await _alert(svc, name)
        assert not created and joined is not None and joined.key == inv.key
    async with session_scope() as s:
        assert len((await s.execute(select(Incident))).scalars().all()) == 1
        assert {a.service for a in (await s.execute(select(Alert))).scalars()} == {
            "inventory",
            "orders",
            "gateway",
        }
        grouped = [
            e.summary
            for e in (
                await s.execute(select(IncidentEvent).where(IncidentEvent.kind == "alert_grouped"))
            ).scalars()
        ]
    assert any("orders depends on inventory (1 hop, topology)" in g for g in grouped)
    assert any("gateway depends on inventory (2 hops, topology)" in g for g in grouped)


async def test_cause_opening_after_its_symptom_is_linked_not_merged(db: None) -> None:
    await _snapshot()
    sym, _ = await _alert("orders", "AnomalousPoolUtilisation")
    cause, created = await _alert("inventory", "DatabasePoolSaturated")
    assert created and sym and cause and sym.key != cause.key
    async with session_scope() as s:
        links = {
            (e.incident_id, e.payload["relation"])
            for e in (
                await s.execute(select(IncidentEvent).where(IncidentEvent.kind == "linked_incident"))
            ).scalars()
        }
    assert links == {(sym.id, "possible_cause"), (cause.id, "possible_symptom")}


async def test_unrelated_service_and_stale_topology_do_not_group(db: None) -> None:
    await _snapshot(age=timedelta(hours=7))  # older than STALE_AFTER: ignored
    await _alert("inventory", "DatabasePoolSaturated")
    _, created = await _alert("orders", "AnomalousPoolUtilisation")
    assert created
    await _snapshot()
    _, created = await _alert("catalog", "HighErrorRate")  # not in the graph at all
    assert created


async def test_refresh_stores_a_sanitised_snapshot_and_survives_jaeger_outage(db: None) -> None:
    def ok(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/api/dependencies"
        return httpx.Response(
            200, json={"data": [*LIVE, {"parent": "orders", "child": "orders", "callCount": 9}]}
        )

    topo.set_transport(httpx.MockTransport(ok))
    try:
        async with session_scope() as s:
            snap = await topo.refresh(s)
            assert snap is not None and len(snap.graph["edges"]) == 3
            got = await topo.latest(s)
            assert got is not None and got[0].dependants("inventory") == {"orders": 1, "gateway": 2}
        topo.set_transport(httpx.MockTransport(lambda r: httpx.Response(503)))
        async with session_scope() as s:
            assert await topo.refresh(s) is None
    finally:
        topo.set_transport(None)


async def test_topology_and_blast_radius_api(db: None) -> None:
    from tests.integration.helpers import client, login, make_user

    await make_user("vic", "viewer")
    async with client() as c:
        h = await login(c, "vic")
        missing = await c.get("/api/v1/topology", headers=h)
        assert missing.status_code == 404  # no snapshot yet: says so, does not invent one
        await _snapshot()
        inv, _ = await _alert("inventory", "DatabasePoolSaturated")
        await _alert("gateway", "UpstreamErrors")
        assert inv is not None
        t = (await c.get("/api/v1/topology", headers=h)).json()
        svc = {s["service"]: s["open_incidents"] for s in t["services"]}
        assert [i["key"] for i in svc["inventory"]] == [inv.key] and svc["orders"] == []
        br = (await c.get(f"/api/v1/incidents/{inv.key}/blast-radius", headers=h)).json()
        assert [(d["service"], d["hops"]) for d in br["dependants"]] == [("orders", 1), ("gateway", 2)]
        assert br["dependants"][1]["alerts"] == [
            "UpstreamErrors"
        ]  # the grouped symptom, shown where it appeared
        assert br["dependencies"] == []
        denied = await c.post("/api/v1/topology/refresh", headers=h)
        assert denied.status_code == 403


async def test_disturbed_windows_cover_own_and_upstream_incidents(db: None) -> None:
    """Baselines skip earlier incidents on the service and on what it depends on, not on its callers."""
    from aegis.incidents.lifecycle import Status
    from aegis.incidents.service import transition
    from aegis.telemetry.disturbance import LEAD, SETTLE, disturbed_windows

    await _snapshot()
    inv, _ = await _alert("inventory", "DatabasePoolSaturated")
    assert inv is not None
    async with session_scope() as s:
        row = await s.get(Incident, inv.id)
        assert row is not None
        for to in (Status.TRIAGED, Status.ESCALATED, Status.RESOLVED):
            await transition(s, row, to, actor="test", reason="test")
        resolved = row.resolved_at
        detected = row.detected_at
    assert resolved is not None
    now = utcnow()
    async with session_scope() as s:
        # orders depends on inventory: inventory's incident disturbed orders too.
        w_orders = await disturbed_windows(s, "orders", now - timedelta(hours=1), now)
        # gateway is a caller of orders, not a dependency: it does not disturb inventory's baseline.
        w_inv = await disturbed_windows(s, "inventory", now - timedelta(hours=1), now)
        w_pay = await disturbed_windows(s, "payments", now - timedelta(hours=1), now)
        w_self = await disturbed_windows(
            s, "inventory", now - timedelta(hours=1), now, exclude_incident=inv.id
        )
    assert len(w_orders) == 1 and w_orders == w_inv
    a, b = w_inv[0]
    assert a <= (detected - LEAD).timestamp() + 1 and b == pytest.approx((resolved + SETTLE).timestamp())
    assert w_pay == [] and w_self == []


async def test_new_symptom_prefers_a_newer_upstream_incident_regression_2026_12_10(db: None) -> None:
    """INC-0027/0028: an older orders pool incident must not absorb the orders errors of a newer inventory fault."""
    await _snapshot()
    older, created = await _alert("orders", "AnomalousPoolUtilisation")
    assert created and older is not None
    cause, created = await _alert("inventory", "DatabasePoolSaturated")
    assert created and cause is not None
    joined, created = await _alert("orders", "HighErrorRate")  # a new kind of signal on orders
    assert not created and joined is not None and joined.key == cause.key
    again, _ = await _alert(
        "orders", "AnomalousPoolUtilisation"
    )  # the older incident's own signal stays there
    assert again is not None and again.key == older.key
    async with session_scope() as s:
        grouped = [
            e.summary
            for e in (
                await s.execute(select(IncidentEvent).where(IncidentEvent.kind == "alert_grouped"))
            ).scalars()
        ]
    assert any(f"preferred to older {older.key} on orders" in g for g in grouped)
