"""Proving Ground end to end: a catalogued scenario through the real investigation graph, scored."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from aegis.core.config import get_settings
from aegis.proving.runner import load_catalogue, run

pytestmark = pytest.mark.integration
CATALOGUE = Path(__file__).resolve().parents[3] / "scenarios" / "proving-ground.yaml"


async def test_grouped_pool_exhaustion_is_attributed_to_inventory(
    db: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = get_settings()
    # The runner overrides these process-wide; register their current values so the test restores them.
    for k in (
        "AEGIS_DATABASE_URL",
        "AEGIS_REDIS_URL",
        "AEGIS_TELEMETRY_BACKEND",
        "AEGIS_TELEMETRY_FIXTURE_DIR",
        "AEGIS_AUTO_PLAN_REMEDIATION",
    ):
        old = os.environ.get(k)
        monkeypatch.setenv(k, old or "x")
        if old is None:
            monkeypatch.delenv(k)
    report = await run(
        load_catalogue(CATALOGUE),
        work_db=s.database_url,
        work_redis=s.redis_url,
        main_db=None,
        only={"pool-exhaustion-inventory-grouped", "psp-outage-payments"},
        progress=lambda _m: None,
    )
    get_settings.cache_clear()
    by = {(r["scenario"], r["variant"]): r for r in report["results"]}
    grouped = by[("pool-exhaustion-inventory-grouped", "multi_agent")]
    assert grouped["status"] == "completed", grouped.get("error")
    sc = grouped["scores"]
    assert sc["root_cause_correct"] and sc["misattributed"] == [] and len(sc["incidents"]) >= 1
    assert sc["actions"][0] == "rollout_restart"
    # The naive baseline blames the service that alerted first (orders): wrong.
    assert not by[("pool-exhaustion-inventory-grouped", "alert_baseline")]["scores"]["root_cause_correct"]
    # Nothing in the catalogue fits an external provider outage: AEGIS escalates and proposes nothing.
    psp = by[("psp-outage-payments", "multi_agent")]["scores"]
    assert psp["leading_correct"] and not psp["false_conclusion"] and psp["actions"] == []
    assert report["providers"] == ["heuristic"]
    assert report["summary"]["multi_agent"]["false_conclusions"] == 0
