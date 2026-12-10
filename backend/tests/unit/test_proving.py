"""Proving Ground: catalogue loading, scoring and the work-database guard (no database needed)."""

from __future__ import annotations

from pathlib import Path

import pytest

from aegis.proving.runner import Scenario, _score, check_work_db, load_catalogue, score_baseline, summarise
from aegis.proving.synth import ScenarioSpec

CATALOGUE = Path(__file__).resolve().parents[3] / "scenarios" / "proving-ground.yaml"


def _sc(truth: dict, alerts: list[dict] | None = None) -> Scenario:
    return Scenario(
        id="x",
        title="x",
        spec=ScenarioSpec(name="x", origin=truth["service"], fault=truth["fault_class"]),
        alerts=alerts or [{"alertname": "HighLatencyP95", "service": "orders"}],
        truth=truth,
    )


def test_catalogue_loads_and_is_well_formed() -> None:
    cat = load_catalogue(CATALOGUE)
    assert len(cat) >= 10  # blueprint MVP: at least 10 failure scenarios
    for sc in cat:
        assert sc.alerts and sc.truth["service"] and sc.truth["fault_class"] == sc.spec.fault
        # A dependency failure is attributed to the failing dependency, not the service that saw the errors.
        assert sc.spec.origin == sc.truth["service"] or sc.truth["fault_class"] == "dependency_failure"
    # Every fault class AEGIS can conclude is exercised at least once.
    from typing import get_args

    from aegis.agents.context import FaultClass

    assert {sc.spec.fault for sc in cat} == set(get_args(FaultClass)) - {"unknown"}
    grouped = next(s for s in cat if s.topology)
    assert grouped.alerts[0]["service"] != grouped.truth["service"], "the hard case alerts on a caller first"


def test_scoring_root_cause_action_and_brier() -> None:
    sc = _sc({"service": "orders", "fault_class": "db_pool_exhaustion", "actions": ["rollout_restart"]})
    good = _score(
        sc,
        service="orders",
        fault="db_pool_exhaustion",
        confidence=0.9,
        actions=["rollout_restart"],
        outcome="x",
        concluded=True,
    )
    assert good["root_cause_correct"] and good["action_correct"] and good["brier"] == pytest.approx(0.01)
    wrong = _score(
        sc,
        service="gateway",
        fault="db_pool_exhaustion",
        confidence=0.8,
        actions=["rollout_restart"],
        outcome="x",
        concluded=True,
    )
    assert not wrong["root_cause_correct"] and wrong["brier"] == pytest.approx(0.64)
    # Nothing in the catalogue fits: escalating with no proposal is the right answer.
    ext = _sc({"service": "payments", "fault_class": "dependency_failure", "actions": []})
    assert _score(
        ext,
        service="payments",
        fault="dependency_failure",
        confidence=0.7,
        actions=[],
        outcome="escalated",
        concluded=False,
    )["action_correct"]
    assert not _score(
        ext,
        service="payments",
        fault="dependency_failure",
        confidence=0.7,
        actions=["rollout_restart"],
        outcome="x",
        concluded=True,
    )["action_correct"]


def test_escalating_with_the_right_lead_is_not_a_false_conclusion() -> None:
    sc = _sc({"service": "orders", "fault_class": "db_pool_exhaustion", "actions": ["rollout_restart"]})
    esc = _score(
        sc,
        service="orders",
        fault="db_pool_exhaustion",
        confidence=0.5,
        actions=[],
        outcome="escalated",
        concluded=False,
    )
    assert esc["leading_correct"] and not esc["root_cause_correct"] and not esc["false_conclusion"]
    bad = _score(
        sc,
        service="gateway",
        fault="error_burst",
        confidence=0.9,
        actions=["rollout_restart"],
        outcome="x",
        concluded=True,
    )
    assert bad["false_conclusion"] and not bad["root_cause_correct"]


def test_baseline_blames_first_alert() -> None:
    sc = _sc(
        {"service": "inventory", "fault_class": "db_pool_exhaustion", "actions": ["rollout_restart"]},
        alerts=[{"alertname": "UpstreamErrors", "service": "orders"}],
    )
    b = score_baseline(sc)
    assert (
        b["service"] == "orders" and b["fault_class"] == "dependency_failure" and not b["root_cause_correct"]
    )
    assert b["brier"] is None and b["action_correct"] is None


def test_summary_counts_errors_separately() -> None:
    rows = [
        {
            "variant": "multi_agent",
            "status": "completed",
            "duration_s": 2.0,
            "scores": {
                "root_cause_correct": True,
                "service_correct": True,
                "fault_correct": True,
                "action_correct": True,
                "brier": 0.04,
                "misattributed": [],
            },
        },
        {
            "variant": "multi_agent",
            "status": "completed",
            "duration_s": 4.0,
            "scores": {
                "root_cause_correct": False,
                "service_correct": True,
                "fault_correct": False,
                "action_correct": False,
                "brier": 0.5,
                "misattributed": ["INC-0002"],
            },
        },
        {"variant": "multi_agent", "status": "error", "scores": {}},
        {
            "variant": "alert_baseline",
            "status": "completed",
            "duration_s": 0.0,
            "scores": {
                "root_cause_correct": False,
                "service_correct": False,
                "fault_correct": False,
                "action_correct": None,
                "brier": None,
            },
        },
    ]
    s = summarise(rows)
    m = s["multi_agent"]
    assert (m["scenarios"], m["completed"], m["errors"]) == (3, 2, 1)
    assert m["root_cause_accuracy"] == 0.5 and m["brier"] == 0.27 and m["misattributions"] == 1
    assert s["alert_baseline"]["action_accuracy"] is None


@pytest.mark.parametrize(
    "url",
    ["postgresql+asyncpg://a:b@h/aegis", "postgresql+asyncpg://a:b@h/production"],
)
def test_work_db_guard_refuses_real_databases(url: str) -> None:
    with pytest.raises(SystemExit):
        check_work_db(url, None)


def test_work_db_guard_refuses_the_main_database() -> None:
    url = "postgresql+asyncpg://a:b@h/aegis_proving"
    check_work_db(url, "postgresql+asyncpg://a:b@h/aegis")
    with pytest.raises(SystemExit):
        check_work_db(url, url)


def test_config_change_scenario_records_a_config_change_and_no_new_version(tmp_path: Path) -> None:
    import json

    from aegis.proving.synth import write_fixtures

    spec = ScenarioSpec(name="c", origin="payments", fault="config_change", seed=1)
    changes = write_fixtures(spec, tmp_path)
    assert [(c["kind"], c["target"]) for c in changes] == [("config", "payments")]
    assert changes[0]["rel_s"] < -spec.onset_min_before_end * 60  # before the onset
    build = json.loads((tmp_path / "build_info" / "payments.json").read_text())
    assert len(build["series"]) == 1  # same build: the change is configuration only
