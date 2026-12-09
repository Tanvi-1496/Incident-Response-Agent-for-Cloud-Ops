"""Planner validation, the Remediation Confidence Index, recovery judgement and report grounding."""

from __future__ import annotations

import random

import pytest
from pydantic import ValidationError

from aegis.remediation import rci
from aegis.remediation.planner import PlanOutput, ProposedAction, heuristic_plan, sanitise_plan
from aegis.remediation.report import Narrative, _ground, heuristic_narrative
from aegis.remediation.verify import SignalVerdict, judge, overall


def test_model_cannot_name_an_action_outside_the_catalogue() -> None:
    with pytest.raises(ValidationError):
        ProposedAction(action="run_shell", rationale="x", expected_benefit="y")  # type: ignore[arg-type]


def test_sanitise_scopes_to_component_and_drops_invalid_params_and_citations() -> None:
    plan = PlanOutput(
        actions=[
            ProposedAction(
                action="scale_replicas", params={"replicas": 50}, rationale="r", expected_benefit="b"
            ),
            ProposedAction(
                action="rollout_restart", params={"cmd": "rm -rf /"}, rationale="r", expected_benefit="b"
            ),
            ProposedAction(
                action="rollout_restart",
                rationale="r",
                expected_benefit="b",
                evidence=["EV-000001", "EV-999999"],
            ),
        ]
    )
    kept, notes = sanitise_plan(plan, "meridian", "orders", {"EV-000001"})
    assert [k["action"] for k in kept] == ["rollout_restart"]
    assert kept[0]["target"] == {"namespace": "meridian", "name": "orders"}
    assert kept[0]["evidence"] == ["EV-000001"]
    assert any("scale_replicas" in n for n in notes) and any("unknown evidence" in n for n in notes)
    dup = PlanOutput(actions=[plan.actions[2], plan.actions[2]])
    assert len(sanitise_plan(dup, "meridian", "orders", set())[0]) == 1


def test_sanitise_refuses_out_of_scope_component() -> None:
    plan = heuristic_plan("db_pool_exhaustion", "postgres", [], [])
    kept, notes = sanitise_plan(plan, "meridian", "postgres", set())
    assert kept == [] and notes


@pytest.mark.parametrize(
    ("fault", "first"),
    [
        ("db_pool_exhaustion", "rollout_restart"),
        ("deployment_regression", "rollback_deployment"),
        ("cpu_saturation", "scale_replicas"),
        ("dependency_failure", "collect_diagnostics"),
    ],
)
def test_heuristic_plan(fault: str, first: str) -> None:
    plan = heuristic_plan(fault, "orders", ["EV-000001"], ["rollout_restart"])
    assert plan.actions[0].action == first
    kept, _ = sanitise_plan(plan, "meridian", "orders", {"EV-000001"})
    assert kept[0]["action"] == first


def _rci(**kw: object) -> dict[str, object]:
    base: dict[str, object] = dict(
        hypothesis_confidence=0.8,
        hypothesis_status="survived",
        action="rollout_restart",
        tier="MEDIUM",
        fault_class="db_pool_exhaustion",
        runbook_actions=["rollout_restart"],
        baseline_actions=["rollout_restart"],
        preflight_ok=True,
        history=[],
    )
    return rci.compute(**(base | kw))  # type: ignore[arg-type]


def test_rci_is_explained_and_ordered() -> None:
    good = _rci()
    assert {c["name"] for c in good["components"]} == {"diagnosis", "fit", "risk", "preflight", "history"}  # type: ignore[union-attr]
    assert all(c["reason"] for c in good["components"])  # type: ignore[union-attr]
    assert abs(sum(c["weight"] for c in good["components"]) - 1.0) < 1e-9  # type: ignore[union-attr]
    assert _rci(preflight_ok=False)["score"] <= 20  # type: ignore[operator]
    assert _rci(preflight_ok=None)["score"] < good["score"]  # type: ignore[operator]
    assert _rci(hypothesis_status="inconclusive")["score"] < good["score"]  # type: ignore[operator]
    assert _rci(runbook_actions=[], baseline_actions=[])["score"] < good["score"]  # type: ignore[operator]
    assert _rci(tier="HIGH")["score"] < good["score"]  # type: ignore[operator]
    assert _rci(history=[True, True, True])["score"] > _rci(history=[False, False, False])["score"]  # type: ignore[operator]


def _pts(base: float, after: float, healed_at: float | None, noise: float = 0.01) -> list[list[float]]:
    rng = random.Random(3)
    out = []
    for t in range(0, 3600, 15):
        v = base if t < 1800 or (healed_at is not None and t >= healed_at) else after
        out.append([float(t), v + rng.gauss(0, noise)])
    return out


def test_judge_saturated_resource_is_never_recovered_by_a_wide_band() -> None:
    # Live run 4: the 30-min baseline overlapped an earlier pool-exhaustion run, so the
    # band (±1.19) exceeded the 0-1 range. A pool still at 100 % must still fail.
    pts = [[float(t), (1.0 if (t // 60) % 2 else 0.4)] for t in range(0, 1800, 15)]
    pts += [[float(t), 1.0] for t in range(1800, 2400, 15)]
    assert judge(pts, 1800, 2000, "ratio", "higher", 4.0, 0.25)[0] == "recovered"  # the old blind spot
    assert judge(pts, 1800, 2000, "ratio", "higher", 4.0, 0.25, saturation=0.99)[0] == "still_degraded"
    healthy = pts[:120] + [[float(t), 0.2] for t in range(1800, 2400, 15)]
    assert judge(healthy, 1800, 2000, "ratio", "higher", 4.0, 0.25, saturation=0.99)[0] == "recovered"


def test_judge_recovered_still_degraded_and_insufficient() -> None:
    assert judge(_pts(0.3, 1.0, 3000), 1700, 3200, "ratio", "higher", 4.0, 0.25)[0] == "recovered"
    status, d = judge(_pts(0.3, 1.0, None), 1700, 3200, "ratio", "higher", 4.0, 0.25)
    assert status == "still_degraded" and d["bad_fraction"] == 1.0
    assert judge(_pts(0.3, 1.0, 3000), 1700, 3590, "ratio", "higher", 4.0)[0] == "insufficient_data"
    # Lower-is-better signals are not "degraded" when they improve.
    assert judge(_pts(0.3, 0.0, None), 1700, 3200, "ratio", "higher", 4.0)[0] == "recovered"


def _v(sig: str, status: str, was: bool) -> SignalVerdict:
    return SignalVerdict(sig, status, None, None, None, None, was, None, "")


def test_overall_verdict() -> None:
    assert overall([_v("a", "recovered", True), _v("b", "recovered", False)]) == "verified"
    assert overall([_v("a", "recovered", True), _v("b", "still_degraded", False)]) == "failed"
    assert overall([_v("a", "insufficient_data", True)]) == "inconclusive"
    assert overall([_v("a", "recovered", False), _v("b", "no_data", False)]) == "inconclusive"


def test_report_grounding_removes_invented_evidence() -> None:
    assert _ground("see EV-000001 and EV-123456", {"EV-000001"}) == "see EV-000001 and [unverified]"
    facts = {
        "incident": {"title": "t", "service": "orders", "detected_at": "x", "resolved_at": None},
        "root_cause": {
            "title": "pool",
            "confidence": 0.8,
            "supporting": ["EV-000001"],
            "fault_class": "db_pool_exhaustion",
        },
        "action": None,
        "verification": None,
    }
    n = heuristic_narrative(facts)
    assert isinstance(n, Narrative) and "EV-000001" in n.summary and n.lessons
