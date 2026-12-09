"""Published Proving Ground batches are readable by any signed-in user and summarised per variant."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from aegis.db.models import ProvingRun
from aegis.db.session import session_scope
from tests.integration.helpers import client, login, make_user

pytestmark = pytest.mark.integration


async def test_batches_and_runs(db: None) -> None:
    truth = {"service": "orders", "fault_class": "db_pool_exhaustion", "actions": ["rollout_restart"]}
    async with session_scope() as s:
        for variant, ok in (("multi_agent", True), ("alert_baseline", False)):
            s.add(
                ProvingRun(
                    scenario_id="pool",
                    variant=variant,
                    status="completed",
                    ground_truth=truth,
                    scores={
                        "root_cause_correct": ok,
                        "leading_correct": ok,
                        "concluded": True,
                        "false_conclusion": not ok,
                        "action_correct": ok if variant == "multi_agent" else None,
                        "brier": 0.01 if variant == "multi_agent" else None,
                        "misattributed": [],
                        "duration_s": 1.5,
                    },
                    provider="heuristic" if variant == "multi_agent" else None,
                    batch="PG-1",
                    finished_at=datetime.now(UTC),
                )
            )
    await make_user("v1", "viewer")
    async with client() as c:
        assert (await c.get("/api/v1/proving/batches")).status_code == 401
        h = await login(c, "v1")
        r = await c.get("/api/v1/proving/batches", headers=h)
        assert r.status_code == 200
        (b,) = r.json()
        assert b["batch"] == "PG-1" and b["scenarios"] == 1 and b["providers"] == ["heuristic"]
        assert b["summary"]["multi_agent"]["root_cause_accuracy"] == 1.0
        assert b["summary"]["alert_baseline"]["false_conclusions"] == 1
        runs = (await c.get("/api/v1/proving/batches/PG-1", headers=h)).json()
        assert {x["variant"] for x in runs} == {"multi_agent", "alert_baseline"}
        assert (await c.get("/api/v1/proving/batches/nope", headers=h)).status_code == 404
