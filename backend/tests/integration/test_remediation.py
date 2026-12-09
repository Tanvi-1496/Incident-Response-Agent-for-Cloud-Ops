"""The remediation half of the incident lifecycle, end to end on fixture telemetry and an in-process Warden:
plan → pre-flight → human approval through the API → Warden execution → independent verification → report."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from aegis.audit.chain import verify_chain
from aegis.core.clock import utcnow
from aegis.core.config import get_settings
from aegis.db.models import ActionProposal, Approval, AuditRecord, Incident, IncidentReport
from aegis.db.session import session_scope
from aegis.events.bus import JOBS_STREAM, get_redis
from aegis.orchestration.worker import Investigator, handle_job
from aegis.proving.synth import ScenarioSpec, write_fixtures
from aegis.remediation import client as warden_client
from aegis.remediation import graph as rgraph
from aegis.remediation.executors import DryRunExecutor
from aegis.warden.app import app as warden_app
from aegis.warden.app import set_executor
from tests.integration.helpers import client, login, make_user
from tests.integration.test_investigation import _alert, _scenario

pytestmark = pytest.mark.integration

POOL = ScenarioSpec(
    name="pool",
    origin="orders",
    fault="db_pool_exhaustion",
    error_message="psycopg_pool.PoolTimeout: couldn't get a connection after 5.00 sec",
)


@pytest.fixture
async def warden(db: None, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[DryRunExecutor]:
    monkeypatch.setenv("AEGIS_RECOVERY_WINDOW_S", "0")
    get_settings.cache_clear()
    ex = DryRunExecutor({"orders": {"replicas": 1, "version": "1.8.1"}})
    set_executor(ex)
    warden_client.set_transport(httpx.ASGITransport(app=warden_app))
    yield ex
    warden_client.set_transport(None)
    set_executor(None)
    get_settings.cache_clear()


async def _last_job() -> tuple[str, dict[str, Any]]:
    ((_, fields),) = await get_redis().xrevrange(JOBS_STREAM, count=1)
    return fields["kind"], json.loads(fields["payload"])


async def _investigate_and_plan(root: Path) -> Investigator:
    starts = await _scenario(POOL, root)
    await _alert("HighLatencyP95", "orders", "warning", starts)
    inv = Investigator()
    res = await inv.investigate("INC-0001")
    assert res["conclusion"]["outcome"] == "root_cause_identified", res.get("degraded")
    out = await inv.remediate("INC-0001")
    assert "__interrupt__" in out, out  # suspended, waiting for a human
    return inv


async def test_approved_restart_is_executed_verified_and_reported(
    fixtures_dir: Path,
    warden: DryRunExecutor,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inv = await _investigate_and_plan(fixtures_dir)
    assert warden.log == []  # planning and pre-flight change nothing
    async with session_scope() as db:
        inc = (await db.execute(select(Incident))).scalar_one()
        assert inc.status == "approval_pending"
        props = (await db.execute(select(ActionProposal).order_by(ActionProposal.rank))).scalars().all()
    top = props[0]
    assert top.action_type == "rollout_restart" and top.target == {"namespace": "meridian", "name": "orders"}
    assert (
        top.status == "approval_pending" and top.preflight and top.preflight["ok"] and top.precondition_hash
    )
    assert top.rci and {c["name"] for c in top.rci["components"]} >= {"diagnosis", "preflight"}

    await make_user("rita", "responder")
    await make_user("ana", "approver")
    async with client() as c:
        rita, ana = await login(c, "rita"), await login(c, "ana")
        actions = (await c.get("/api/v1/incidents/INC-0001/actions", headers=rita)).json()
        a = next(x for x in actions if x["key"] == top.key)
        assert a["required_role"] == "approver" and a["rci"]["score"] > 50
        body = {"action_digest": a["action_digest"], "reason": "pool exhausted, restart per runbook"}
        # A responder cannot approve a MEDIUM action; a stale digest is refused; then the approver approves.
        r = await c.post(f"/api/v1/actions/{top.key}/approve", headers=rita, json=body)
        assert r.status_code == 403, r.text
        r = await c.post(
            f"/api/v1/actions/{top.key}/approve", headers=ana, json=body | {"action_digest": "0" * 64}
        )
        assert r.status_code == 409, r.text
        r = await c.post(f"/api/v1/actions/{top.key}/approve", headers=ana, json=body)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "approved"
        r = await c.post(f"/api/v1/actions/{top.key}/approve", headers=ana, json=body)
        assert r.status_code == 409  # cannot be approved twice
    kind, payload = await _last_job()
    assert kind == "approval" and payload["decision"]["proposal"] == top.key

    # The fix "works": telemetry returns to baseline. Move the verifier's clock forward so the fixture window
    # (relative to "now") contains post-action data.
    write_fixtures(ScenarioSpec(**{**POOL.__dict__, "recovered_min_before_end": 6}), fixtures_dir)
    monkeypatch.setattr(rgraph, "now", lambda: utcnow() + timedelta(minutes=5))
    await handle_job(inv, kind, payload)

    assert [e["action"] for e in warden.log] == ["rollout_restart"]
    async with session_scope() as db:
        inc = (await db.execute(select(Incident))).scalar_one()
        assert inc.status == "resolved", inc.status
        p = (await db.execute(select(ActionProposal).where(ActionProposal.key == top.key))).scalar_one()
        assert p.status == "verified" and p.executed_at is not None
        ver = p.result["verification"]
        assert ver["outcome"] == "verified"
        assert {s["signal"] for s in ver["signals"]} == {
            "db_pool_utilisation",
            "memory_rss",
            "error_ratio",
            "latency_p95",
        }
        assert all(s["evidence"] for s in ver["signals"])
        assert any(s["was_degraded"] for s in ver["signals"])
        others = [
            x.status
            for x in (await db.execute(select(ActionProposal).where(ActionProposal.key != top.key))).scalars()
        ]
        assert all(s == "not_selected" for s in others)
        appr = (await db.execute(select(Approval))).scalar_one()
        assert appr.decision == "approved"
        rep = (await db.execute(select(IncidentReport))).scalar_one()
        assert top.key in rep.markdown and "verified" in rep.markdown
        # Regression (live run 4): the executor line read "via the None executor" and dropped the label.
        assert "via the dryrun executor (local simulation)" in rep.markdown
        actions = [
            a.action for a in (await db.execute(select(AuditRecord).order_by(AuditRecord.id))).scalars()
        ]
        assert (
            actions.index("action.approved")
            < actions.index("warden.execute_started")
            < actions.index("warden.execute_succeeded")
        )
    async with session_scope() as db:
        assert (await verify_chain(db)).ok

    # A redelivered approval job must not execute the action again.
    await handle_job(inv, kind, payload)
    assert len(warden.log) == 1

    async with client() as c:
        reps = (await c.get("/api/v1/incidents/INC-0001/reports", headers=await login(c, "rita"))).json()
        assert reps and reps[0]["kind"] == "summary"


async def test_failed_recovery_is_escalated_with_rollback_available(
    fixtures_dir: Path,
    warden: DryRunExecutor,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inv = await _investigate_and_plan(fixtures_dir)
    async with session_scope() as db:
        top = (await db.execute(select(ActionProposal).order_by(ActionProposal.rank))).scalars().first()
        assert top is not None
    await make_user("ana", "approver")
    async with client() as c:
        ana = await login(c, "ana")
        a = (await c.get(f"/api/v1/actions/{top.key}", headers=ana)).json()
        r = await c.post(
            f"/api/v1/actions/{top.key}/approve", headers=ana, json={"action_digest": a["action_digest"]}
        )
        assert r.status_code == 200, r.text
    kind, payload = await _last_job()
    # Telemetry does NOT recover: the incident must not be marked resolved.
    monkeypatch.setattr(rgraph, "now", lambda: utcnow() + timedelta(minutes=5))
    await handle_job(inv, kind, payload)
    async with session_scope() as db:
        inc = (await db.execute(select(Incident))).scalar_one()
        assert inc.status == "escalated"
        p = await db.get(ActionProposal, top.id)
        assert p is not None and p.result["verification"]["outcome"] == "failed" and p.rollback
    async with client() as c:
        ana = await login(c, "ana")
        r = await c.post(f"/api/v1/actions/{top.key}/rollback", headers=ana, json={"reason": "no recovery"})
        assert r.status_code == 200, r.text
        assert r.json()["result"]["rolled_back"]["rolled_back"] is True


async def test_rejection_executes_nothing(fixtures_dir: Path, warden: DryRunExecutor) -> None:
    inv = await _investigate_and_plan(fixtures_dir)
    async with session_scope() as db:
        top = (await db.execute(select(ActionProposal).order_by(ActionProposal.rank))).scalars().first()
        assert top is not None
    await make_user("rita", "responder")
    async with client() as c:
        rita = await login(c, "rita")
        r = await c.post(f"/api/v1/actions/{top.key}/reject", headers=rita, json={"reason": "freeze window"})
        assert r.status_code == 200, r.text
    await handle_job(inv, *await _last_job())
    assert warden.log == []
    async with session_scope() as db:
        inc = (await db.execute(select(Incident))).scalar_one()
        assert inc.status == "escalated"
        assert (await db.execute(select(IncidentReport))).scalar_one().markdown


async def test_unreachable_warden_escalates_without_approval(
    fixtures_dir: Path, db: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AEGIS_WARDEN_URL", "http://127.0.0.1:9")
    get_settings.cache_clear()
    starts = await _scenario(POOL, fixtures_dir)
    await _alert("HighLatencyP95", "orders", "warning", starts)
    inv = Investigator()
    await inv.investigate("INC-0001")
    out = await inv.remediate("INC-0001")
    assert "__interrupt__" not in out and out["outcome"] == "preflight_failed"
    async with session_scope() as db:
        inc = (await db.execute(select(Incident))).scalar_one()
        assert inc.status == "escalated"
        p = (await db.execute(select(ActionProposal).order_by(ActionProposal.rank))).scalars().first()
        assert p is not None and p.status == "proposed" and "unreachable" in p.preflight["error"]
    get_settings.cache_clear()
