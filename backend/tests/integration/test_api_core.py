from __future__ import annotations

import asyncio
import json

import pytest
from sqlalchemy import text

from aegis.db.session import session_scope
from aegis.security.webhook import sign
from tests.integration.helpers import client, login, make_user

pytestmark = pytest.mark.integration


def am_payload(
    alertname: str = "HighErrorRate",
    service: str = "orders",
    severity: str = "critical",
    status: str = "firing",
    pod: str = "orders-1",
) -> bytes:
    return json.dumps(
        {
            "status": status,
            "alerts": [
                {
                    "status": status,
                    "labels": {
                        "alertname": alertname,
                        "service": service,
                        "namespace": "meridian",
                        "severity": severity,
                        "pod": pod,
                    },
                    "annotations": {
                        "summary": f"{service} error rate high",
                        "description": "token=ghp_aBcDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
                    },
                    "startsAt": "2026-12-09T10:00:00Z",
                }
            ],
        }
    ).encode()


async def post_alert(c, body: bytes, signed: bool = True):  # type: ignore[no-untyped-def]
    headers = {"Content-Type": "application/json"}
    if signed:
        headers["X-Aegis-Signature"] = sign(body)
    return await c.post("/api/v1/alerts/alertmanager", content=body, headers=headers)


async def test_health_and_ready(db: None) -> None:
    async with client() as c:
        assert (await c.get("/healthz")).json()["status"] == "ok"
        r = await c.get("/readyz")
        assert r.status_code == 200 and r.json()["checks"] == {"database": "ok", "redis": "ok"}
        assert "X-Correlation-ID" in r.headers


async def test_login_and_me(db: None) -> None:
    await make_user("alice", "responder")
    async with client() as c:
        h = await login(c, "alice")
        me = (await c.get("/api/v1/me", headers=h)).json()
        assert me["username"] == "alice" and me["role"] == "responder"
        bad = await c.post("/api/v1/auth/token", data={"username": "alice", "password": "nope-nope-nope"})
        assert bad.status_code == 401 and bad.json()["error"]["code"] == "unauthenticated"
        ghost = await c.post("/api/v1/auth/token", data={"username": "ghost", "password": "nope-nope-nope"})
        assert ghost.json()["error"]["message"] == bad.json()["error"]["message"]
        assert (await c.get("/api/v1/me")).status_code == 401


async def test_login_rate_limit(db: None) -> None:
    await make_user("bob", "viewer")
    async with client() as c:
        codes = [
            (await c.post("/api/v1/auth/token", data={"username": "bob", "password": "x" * 12})).status_code
            for _ in range(12)
        ]
        assert 429 in codes


async def test_webhook_requires_signature(db: None) -> None:
    async with client() as c:
        r = await post_alert(c, am_payload(), signed=False)
        assert r.status_code == 401


async def test_alert_creates_incident_dedups_and_redacts(db: None) -> None:
    await make_user("alice", "responder")
    async with client() as c:
        r1 = await post_alert(c, am_payload(pod="orders-1"))
        assert r1.json()["incidents_created"] == ["INC-0001"]
        r2 = await post_alert(c, am_payload(pod="orders-2"))  # same fingerprint, different pod
        assert r2.json()["incidents_created"] == [] and r2.json()["incidents_updated"] == ["INC-0001"]
        r3 = await post_alert(
            c, am_payload(alertname="HighLatency", severity="page")
        )  # same service → grouped
        assert r3.json()["incidents_updated"] == ["INC-0001"]

        h = await login(c, "alice")
        inc = (await c.get("/api/v1/incidents/INC-0001", headers=h)).json()
        assert inc["alert_count"] == 3
        assert inc["severity"] == "sev1"  # escalated by the 'page' alert
        assert inc["status"] == "detected"

        alerts = (await c.get("/api/v1/incidents/INC-0001/alerts", headers=h)).json()
        assert all("ghp_" not in json.dumps(a) for a in alerts), "secrets must be redacted before storage"

        events = (await c.get("/api/v1/incidents/INC-0001/events", headers=h)).json()
        kinds = [e["kind"] for e in events]
        assert kinds[0] == "detected" and "severity_changed" in kinds and kinds.count("alert_grouped") == 2

        listing = (await c.get("/api/v1/incidents", params={"state": "open"}, headers=h)).json()
        assert listing["total"] == 1


async def test_job_enqueued_for_new_incident(db: None) -> None:
    from aegis.events.bus import JOBS_STREAM, get_redis

    async with client() as c:
        await post_alert(c, am_payload())
    entries = await get_redis().xrange(JOBS_STREAM)
    assert entries and entries[0][1]["kind"] == "investigate"


async def test_rbac_and_transitions(db: None) -> None:
    await make_user("vic", "viewer")
    await make_user("rita", "responder")
    async with client() as c:
        await post_alert(c, am_payload())
        hv = await login(c, "vic")
        hr = await login(c, "rita")
        denied = await c.post("/api/v1/incidents/INC-0001/acknowledge", headers=hv)
        assert denied.status_code == 403

        ack = (await c.post("/api/v1/incidents/INC-0001/acknowledge", headers=hr)).json()
        assert ack["owner"]["username"] == "rita" and ack["acknowledged_at"]

        bad = await c.post("/api/v1/incidents/INC-0001/transition", json={"to": "resolved"}, headers=hr)
        assert bad.status_code == 409 and bad.json()["error"]["code"] == "invalid_transition"
        ok = await c.post(
            "/api/v1/incidents/INC-0001/transition", json={"to": "triaged", "reason": "manual"}, headers=hr
        )
        assert ok.json()["status"] == "triaged"

        async with session_scope() as s:
            await s.execute(text("UPDATE incidents SET status = 'resolved' WHERE key = 'INC-0001'"))
        late = await c.post("/api/v1/incidents/INC-0001/acknowledge", headers=hr)
        assert late.status_code == 409 and late.json()["error"]["code"] == "conflict"


async def test_audit_chain_verifies_and_detects_tampering(db: None) -> None:
    await make_user("rita", "responder")
    async with client() as c:
        await post_alert(c, am_payload())
        h = await login(c, "rita")
        await c.post("/api/v1/incidents/INC-0001/acknowledge", headers=h)
        good = (await c.get("/api/v1/audit/verify", headers=h)).json()
        assert good["ok"] and good["records"] >= 3

        async with session_scope() as s:
            await s.execute(text("UPDATE audit_log SET actor = 'mallory' WHERE id = 2"))
        broken = (await c.get("/api/v1/audit/verify", headers=h)).json()
        assert not broken["ok"] and broken["first_break_id"] == 2


async def test_sse_stream_delivers_events(db: None) -> None:
    """Read the SSE generator directly; httpx's ASGI transport buffers whole bodies."""
    from aegis.api.routers.stream import stream
    from aegis.events.bus import publish

    resp = await stream(last_event_id=None, incident=None, _=None)  # type: ignore[arg-type]
    it = resp.body_iterator
    first = await anext(it)
    assert b"connected" in first

    async def later() -> None:
        await asyncio.sleep(0.2)
        await publish("incident.created", {"incident": "INC-0042"})

    task = asyncio.create_task(later())
    chunk = await asyncio.wait_for(anext(it), timeout=5)
    await task
    text_chunk = chunk.decode() if isinstance(chunk, bytes) else str(chunk)
    assert "event: incident.created" in text_chunk and "INC-0042" in text_chunk
