"""Read APIs behind the Investigation Workspace, on a real (fixture-telemetry) investigation."""

from __future__ import annotations

from pathlib import Path

import pytest

from aegis.orchestration.worker import Investigator
from aegis.proving.synth import ScenarioSpec
from tests.integration.helpers import client, login, make_user
from tests.integration.test_investigation import _alert, _scenario

pytestmark = pytest.mark.integration


async def test_workspace_apis(db: None, fixtures_dir: Path) -> None:
    spec = ScenarioSpec(
        name="bad-deploy",
        origin="orders",
        callers=("gateway",),
        fault="deployment_regression",
        new_version="1.9.0",
        error_message='psycopg.errors.UndefinedColumn: column "discount_code" does not exist',
    )
    await _alert("HighErrorRate", "orders", "critical", await _scenario(spec, fixtures_dir))
    await Investigator().investigate("INC-0001")
    await make_user("vic", "viewer")
    await make_user("rita", "responder")
    async with client() as c:
        vic, rita = await login(c, "vic"), await login(c, "rita")
        hyps = (await c.get("/api/v1/incidents/INC-0001/hypotheses", headers=vic)).json()
        root = [h for h in hyps if h["is_root_cause"]]
        assert len(root) == 1 and root[0]["fault_class"] == "deployment_regression" and root[0]["tests"]

        ev = (await c.get("/api/v1/incidents/INC-0001/evidence", headers=vic)).json()
        keys = {e["key"] for e in ev}
        assert set(root[0]["supporting"]) <= keys
        assert any(e["verdict"] == "degraded" for e in ev)
        metric = next(e for e in ev if e["template"] == "error_ratio")
        detail = (await c.get(f"/api/v1/evidence/{metric['key']}", headers=vic)).json()
        assert detail["result"]["series"]
        assert (await c.post(f"/api/v1/evidence/{metric['key']}/replay", headers=vic)).status_code == 403
        rep = (await c.post(f"/api/v1/evidence/{metric['key']}/replay", headers=rita)).json()
        assert rep["match"] is True
        derived = next(e for e in ev if e["kind"] == "test")
        assert (await c.post(f"/api/v1/evidence/{derived['key']}/replay", headers=rita)).status_code == 422
        assert (await c.get("/api/v1/evidence/EV-999999", headers=vic)).status_code == 404

        runs = (await c.get("/api/v1/incidents/INC-0001/agents", headers=vic)).json()
        assert {"triage", "rca", "verification"} <= {r["agent"] for r in runs}
        assert any(r["tool_calls"] for r in runs) and any(r["llm_calls"] for r in runs)

        g = (await c.get("/api/v1/incidents/INC-0001/decision-graph", headers=vic)).json()
        ids = {n["id"] for n in g["nodes"]}
        assert all(e["source"] in ids and e["target"] in ids for e in g["edges"])
        rels = {e["relation"] for e in g["edges"]}
        assert {"collected", "proposed", "supports", "tested_by"} <= rels
