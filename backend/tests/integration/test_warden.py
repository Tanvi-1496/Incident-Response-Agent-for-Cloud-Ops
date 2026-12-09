"""Warden security boundaries, end to end over HTTP, with the audit chain in Postgres."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from aegis.audit.chain import verify_chain
from aegis.db.models import AuditRecord
from aegis.db.session import session_scope
from aegis.remediation.executors import DryRunExecutor
from aegis.warden.app import app, set_executor

pytestmark = pytest.mark.integration
TOKEN = {"Authorization": "Bearer dev-only-insecure-warden-token"}


@pytest.fixture
async def warden(db: None) -> AsyncIterator[tuple[httpx.AsyncClient, DryRunExecutor]]:
    ex = DryRunExecutor({"inventory": {"replicas": 2, "version": "1.4.0"}})
    set_executor(ex)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://warden") as c:
        yield c, ex
    set_executor(None)


def _req(action: str = "rollout_restart", **kw: Any) -> dict[str, Any]:
    return {
        "proposal": "ACT-0001",
        "incident": "INC-0001",
        "action": action,
        "target": {"namespace": "meridian", "name": "inventory"},
        "params": {},
        **kw,
    }


async def test_requires_the_service_token(warden: tuple[httpx.AsyncClient, DryRunExecutor]) -> None:
    c, _ = warden
    assert (await c.post("/v1/preflight", json=_req())).status_code == 401
    bad = {"Authorization": "Bearer guess"}
    assert (await c.post("/v1/execute", json=_req(), headers=bad)).status_code == 401


async def test_preflight_then_execute_with_approval(warden: tuple[httpx.AsyncClient, DryRunExecutor]) -> None:
    c, ex = warden
    pf = (await c.post("/v1/preflight", json=_req(), headers=TOKEN)).json()
    assert pf["ok"] and pf["policy"]["requires_approval"] and pf["state_digest"]
    assert {ch["name"] for ch in pf["checks"]} >= {
        "allowlisted",
        "policy",
        "executor_support",
        "target_exists",
        "dry_run",
    }
    assert ex.log == []  # pre-flight changed nothing

    no_approval = await c.post("/v1/execute", json=_req(precondition_hash=pf["state_digest"]), headers=TOKEN)
    assert no_approval.status_code == 403 and ex.log == []

    ok = await c.post(
        "/v1/execute",
        json=_req(precondition_hash=pf["state_digest"], approvals=[{"role": "approver", "user": "ana"}]),
        headers=TOKEN,
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["simulated"] is True and len(ex.log) == 1

    async with session_scope() as s:
        actions = [
            r.action for r in (await s.execute(select(AuditRecord).order_by(AuditRecord.id))).scalars()
        ]
        assert actions == [
            "warden.preflight",
            "warden.execute_refused",
            "warden.execute_started",
            "warden.execute_succeeded",
        ]
        assert (await verify_chain(s)).ok


async def test_execution_refuses_when_state_changed_since_preflight(
    warden: tuple[httpx.AsyncClient, DryRunExecutor],
) -> None:
    c, ex = warden
    pf = (
        await c.post("/v1/preflight", json=_req("scale_replicas", params={"replicas": 4}), headers=TOKEN)
    ).json()
    ex.known["inventory"]["replicas"] = 5  # someone else scaled it in between
    r = await c.post(
        "/v1/execute",
        json=_req(
            "scale_replicas",
            params={"replicas": 4},
            precondition_hash=pf["state_digest"],
            approvals=[{"role": "admin", "user": "a"}],
        ),
        headers=TOKEN,
    )
    assert r.status_code == 409 and "changed" in r.json()["detail"]
    assert ex.log == []


async def test_unlisted_actions_and_out_of_scope_targets_never_execute(
    warden: tuple[httpx.AsyncClient, DryRunExecutor],
) -> None:
    c, ex = warden
    pf = (await c.post("/v1/preflight", json=_req("exec_shell", params={"cmd": "id"}), headers=TOKEN)).json()
    assert not pf["ok"] and pf["checks"][0]["name"] == "allowlisted" and not pf["checks"][0]["ok"]
    admin = [{"role": "admin", "user": "a", "authorise_high": True, "reason": "trust me, run it now"}]
    r = await c.post(
        "/v1/execute", json=_req("exec_shell", precondition_hash="0" * 64, approvals=admin), headers=TOKEN
    )
    assert r.status_code == 422
    out = _req(precondition_hash="0" * 64, approvals=admin)
    out["target"] = {"namespace": "kube-system", "name": "coredns"}
    assert (await c.post("/v1/execute", json=out, headers=TOKEN)).status_code == 403
    assert ex.log == []


async def test_high_tier_needs_explicit_admin_authorisation(
    warden: tuple[httpx.AsyncClient, DryRunExecutor],
) -> None:
    c, _ = warden
    pf = (await c.post("/v1/preflight", json=_req("rollback_deployment"), headers=TOKEN)).json()
    assert pf["ok"] and pf["policy"]["required_role"] == "admin"
    base = _req("rollback_deployment", precondition_hash=pf["state_digest"])
    r = await c.post(
        "/v1/execute", json=base | {"approvals": [{"role": "approver", "user": "b"}]}, headers=TOKEN
    )
    assert r.status_code == 403
    good = [{"role": "admin", "user": "a", "authorise_high": True, "reason": "release 1.9.0 is broken"}]
    assert (await c.post("/v1/execute", json=base | {"approvals": good}, headers=TOKEN)).status_code == 200
