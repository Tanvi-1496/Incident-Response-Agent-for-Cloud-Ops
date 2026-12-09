"""Topology-aware RCA: a failing dependency that itself depends on the cause is folded into the cause.

Regression for a live run (INC-0022): with orders and gateway symptoms grouped into the inventory incident,
"pool exhaustion in inventory" (40 %) and "failing dependency orders" (32 %) both survived the Tribunal, the
belief split 45 % / 43 % and the incident escalated instead of proposing the fix.
"""

from __future__ import annotations

import math

import pytest

from aegis.agents.rca import HypothesisDraft, RCAOutput, fold_consequences


def _h(fault: str, comp: str, prior: float, relation: str = "supported_cause") -> HypothesisDraft:
    return HypothesisDraft(
        title=f"{fault} {comp}",
        statement=f"{fault} in {comp}",
        fault_class=fault,  # type: ignore[arg-type]
        component=comp,
        prior=prior,
        supporting=["EV-1"],
        relation=relation,  # type: ignore[arg-type]
        reasoning="Supported by: x.",
    )


LIVE = RCAOutput(
    hypotheses=[
        _h("db_pool_exhaustion", "inventory", 0.40),
        _h("dependency_failure", "orders", 0.32),
        _h("error_burst", "inventory", 0.10, "correlated_with"),
        _h("latency_regression", "inventory", 0.05, "correlated_with"),
    ],
    summary="Leading hypothesis: pool exhaustion.",
)
TOPOLOGY = {"gateway": ["orders", "catalog", "inventory", "payments"], "orders": ["inventory", "payments"]}


def test_dependency_hypothesis_on_the_fault_path_is_folded_into_the_cause() -> None:
    out = fold_consequences(LIVE, TOPOLOGY)
    assert [h.fault_class for h in out.hypotheses] == [
        "db_pool_exhaustion",
        "error_burst",
        "latency_regression",
    ]
    lead = out.hypotheses[0]
    assert "orders" in lead.reasoning and "consequence" in lead.reasoning
    assert "Folded 1 dependency hypothesis(es) (orders)" in out.summary
    # Total belief unchanged; freed mass redistributed proportionally (0.40 * 0.87 / 0.55).
    assert math.isclose(sum(h.prior for h in out.hypotheses), 0.87, abs_tol=0.003)
    assert lead.prior == pytest.approx(0.633, abs=0.002)


def test_no_topology_link_keeps_the_rival() -> None:
    out = fold_consequences(LIVE, {"orders": ["payments"]})
    assert out == LIVE


def test_only_a_supported_specific_mechanism_absorbs_a_dependency() -> None:
    weak = RCAOutput(
        hypotheses=[
            _h("db_pool_exhaustion", "inventory", 0.40, "correlated_with"),
            _h("dependency_failure", "orders", 0.32),
        ],
        summary="s",
    )
    assert fold_consequences(weak, TOPOLOGY) == weak
    symptom = RCAOutput(
        hypotheses=[_h("error_burst", "inventory", 0.40), _h("dependency_failure", "orders", 0.32)],
        summary="s",
    )
    assert fold_consequences(symptom, TOPOLOGY) == symptom


def test_the_cause_component_itself_is_never_folded() -> None:
    same = RCAOutput(
        hypotheses=[_h("db_pool_exhaustion", "orders", 0.4), _h("dependency_failure", "orders", 0.3)],
        summary="s",
    )
    assert fold_consequences(same, {"orders": ["orders"]}) == same
