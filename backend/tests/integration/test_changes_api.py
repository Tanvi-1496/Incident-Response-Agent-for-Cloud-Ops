"""Change log: signed CI webhook, responder-only manual records (audited), listing, build_info detection."""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from aegis.changes.service import scan_versions
from aegis.db.models import AuditRecord, Change
from aegis.db.session import session_scope
from aegis.events.bus import get_redis
from aegis.security import webhook
from tests.integration.helpers import client, login, make_user

pytestmark = pytest.mark.integration

BODY = {
    "id": "ci-run-4711",
    "kind": "deployment",
    "target": "inventory",
    "revision": "1.4.0",
    "summary": "Deploy inventory 1.4.0 (pipeline 4711)",
    "details": {"commit": "abc123", "token": "should-be-redacted-secret-value-123456"},
}


async def test_webhook_manual_and_listing(db: None) -> None:
    await make_user("viewer1", "viewer")
    await make_user("resp1", "responder")
    raw = json.dumps(BODY).encode()
    async with client() as c:
        url = "/api/v1/changes/webhook"
        assert (await c.post(url, content=raw)).status_code == 401
        bad = {"X-Aegis-Signature": "sha256=" + "0" * 64, "Content-Type": "application/json"}
        assert (await c.post(url, content=raw, headers=bad)).status_code == 401
        good = {"X-Aegis-Signature": webhook.sign(raw), "Content-Type": "application/json"}
        r = await c.post(url, content=raw, headers=good)
        assert r.status_code == 200 and r.json() == {"recorded": True}
        assert (await c.post(url, content=raw, headers=good)).json() == {"recorded": False}  # idempotent
        big = json.dumps({**BODY, "summary": "x" * 20000}).encode()
        assert (
            await c.post(url, content=big, headers={"X-Aegis-Signature": webhook.sign(big)})
        ).status_code == 422

        manual = {**BODY, "id": "hotfix-1", "kind": "config", "summary": "Raise pool size to 10"}
        hv = await login(c, "viewer1")
        assert (await c.post("/api/v1/changes", json=manual, headers=hv)).status_code == 403
        hr = await login(c, "resp1")
        assert (await c.post("/api/v1/changes", json=manual, headers=hr)).json() == {"recorded": True}
        bad_target = {**manual, "id": "x2", "target": "inventory; rm -rf /"}
        assert (await c.post("/api/v1/changes", json=bad_target, headers=hr)).status_code == 422

        rows = (await c.get("/api/v1/changes", params={"service": "inventory"}, headers=hv)).json()
        assert [x["source"] for x in rows] == ["manual", "webhook"]
        assert "should-be-redacted" not in json.dumps(rows)
        assert (await c.get("/api/v1/changes", params={"kind": "config"}, headers=hv)).json()[0][
            "kind"
        ] == "config"
    async with session_scope() as s:
        actions = list((await s.execute(select(AuditRecord.action))).scalars())
    assert actions.count("change.recorded") == 2


async def test_build_info_scan_records_new_versions_once(db: None) -> None:
    series = [
        {"labels": {"service": "inventory", "version": "1.0.0"}, "points": [[1_796_800_000.0, 1.0]]},
        {"labels": {"service": "inventory", "version": "1.1.0"}, "points": [[1_796_800_600.0, 1.0]]},
    ]
    r = get_redis()
    async with session_scope() as s:
        assert await scan_versions(r, s, "inventory", "meridian", series) == ["1.1.0"]
    async with session_scope() as s:
        assert await scan_versions(r, s, "inventory", "meridian", series) == []
        rows = list((await s.execute(select(Change))).scalars())
    assert len(rows) == 1 and rows[0].source == "prometheus:build_info" and rows[0].revision == "1.1.0"
    assert "was 1.0.0" in rows[0].summary and rows[0].ts.timestamp() == 1_796_800_600.0
