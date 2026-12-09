from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from aegis.agents.correlation import ChangeCandidate, CorrelationReport, Onset, correlate
from aegis.agents.rca import HypothesisDraft, RCAOutput
from aegis.agents.tribunal import (
    FalsificationResult,
    PlannedTest,
    RunContext,
    VerificationPlan,
    _change_precedes,
    _dependency_unhealthy,
    _origin_first,
    heuristic_plan,
    mark_non_diagnostic,
    normalise,
    sanitise_plan,
    update_confidence,
)
from aegis.telemetry.evidence import Evidence

T0 = datetime(2026, 12, 9, 16, 0, tzinfo=UTC)


def _hyp(fault: str, component: str = "orders", prior: float = 0.5) -> HypothesisDraft:
    return HypothesisDraft(
        title="t",
        statement="s",
        fault_class=fault,
        component=component,
        prior=prior,  # type: ignore[arg-type]
        supporting=["EV-000001"],
        relation="correlated_with",
        reasoning="r",
    )


def _ev(key: str, template: str, service: str, stats: dict) -> Evidence:  # type: ignore[type-arg]
    return Evidence(
        key, template, "metric", "prometheus", "q", {"service": service}, T0, T0, "summary", stats, "d"
    )


def _rc(
    corr: CorrelationReport, evidence: list[Evidence] | None = None, known: set[str] | None = None
) -> RunContext:
    return RunContext(
        evidence=evidence or [],
        corr=corr,
        collector=SimpleNamespace(),
        window={},  # type: ignore[arg-type]
        known_services=known or {"orders", "gateway"},
    )


class TestConfidence:
    def test_survival_raises_refutation_lowers(self) -> None:
        up, s1 = update_confidence(0.5, [FalsificationResult("H1", "x", "survived", {}, [], "", 1.0)])
        down, s2 = update_confidence(0.5, [FalsificationResult("H1", "x", "refuted", {}, [], "", 1.0)])
        assert up == 0.8 and s1 == "survived"
        assert round(down, 3) == 0.091 and s2 == "refuted"

    def test_weak_refutation_does_not_condemn(self) -> None:
        _, status = update_confidence(0.5, [FalsificationResult("H1", "x", "refuted", {}, [], "", 0.6)])
        assert status == "inconclusive"

    def test_normalise_keeps_mass_for_unknown_causes(self) -> None:
        out = normalise({"H1": 0.98, "H2": 0.4})
        assert abs(sum(out.values()) - 0.95) < 1e-3 and out["H1"] > out["H2"]

    def test_identical_outcomes_are_non_diagnostic(self) -> None:
        res = {
            "H1": [FalsificationResult("H1", "origin_first", "survived", {}, [], "")],
            "H2": [FalsificationResult("H2", "origin_first", "survived", {}, [], "")],
        }
        mark_non_diagnostic(res)
        assert all(r.weight == 0 and r.observed["diagnostic"] is False for rs in res.values() for r in rs)
        conf, status = update_confidence(0.3, res["H1"])
        assert round(conf, 6) == 0.3 and status == "inconclusive"


class TestPlans:
    def test_heuristic_plan_only_uses_applicable_tests(self) -> None:
        rca = RCAOutput(hypotheses=[_hyp("deployment_regression"), _hyp("cpu_saturation")], summary="s")
        plan = heuristic_plan(rca, ["H1", "H2"])
        h1 = {t.test for t in plan.tests if t.hypothesis == "H1"}
        h2 = {t.test for t in plan.tests if t.hypothesis == "H2"}
        assert "change_precedes_onset" in h1 and "direct_signal_degraded" not in h1
        assert "direct_signal_degraded" in h2 and "change_precedes_onset" not in h2

    def test_sanitise_drops_inapplicable_and_unknown_and_adds_origin_first(self) -> None:
        rca = RCAOutput(hypotheses=[_hyp("cpu_saturation")], summary="s")
        plan = VerificationPlan(
            tests=[
                PlannedTest(hypothesis="H1", test="change_precedes_onset", rationale="x"),
                PlannedTest(hypothesis="H9", test="origin_first", rationale="x"),
                PlannedTest(hypothesis="H1", test="direct_signal_degraded", rationale="x"),
                PlannedTest(hypothesis="H1", test="direct_signal_degraded", rationale="dup"),
            ]
        )
        out = sanitise_plan(plan, rca, ["H1"])
        assert [(t.hypothesis, t.test) for t in out] == [
            ("H1", "direct_signal_degraded"),
            ("H1", "origin_first"),
        ]


class TestRunners:
    async def test_origin_first_refutes_a_downstream_component(self) -> None:
        corr = CorrelationReport(
            onsets=[
                Onset(service="orders", signal="error_ratio", onset=T0, evidence="EV-1"),
                Onset(
                    service="gateway", signal="error_ratio", onset=T0 + timedelta(minutes=2), evidence="EV-2"
                ),
            ],
            origin_service="orders",
        )
        out, _, cited, _ = await _origin_first(_hyp("error_burst", "gateway"), _rc(corr))
        assert out == "refuted" and "EV-1" in cited
        out, *_ = await _origin_first(_hyp("error_burst", "orders"), _rc(corr))
        assert out == "survived"

    async def test_change_after_onset_refutes_deploy(self) -> None:
        corr = CorrelationReport(
            origin_service="orders",
            changes_before_onset=[
                ChangeCandidate(
                    service="orders",
                    what="deployment 1.9.0",
                    at=T0 + timedelta(minutes=1),
                    minutes_before_onset=-1.0,
                    evidence="EV-7",
                )
            ],
        )
        out, obs, *_ = await _change_precedes(_hyp("deployment_regression"), _rc(corr))
        assert out == "refuted" and "after the onset" in obs["reason"]

    async def test_no_change_at_all_refutes_deploy(self) -> None:
        corr = CorrelationReport(origin_service="orders")
        ev = [_ev("EV-3", "build_info", "orders", {"verdict": "normal", "new_versions": []})]
        out, _, cited, _ = await _change_precedes(_hyp("deployment_regression"), _rc(corr, ev))
        assert out == "refuted" and cited == ["EV-3"]

    async def test_blaming_the_failing_service_as_its_own_dependency_is_refuted(self) -> None:
        corr = CorrelationReport(origin_service="orders")
        out, *_ = await _dependency_unhealthy(_hyp("dependency_failure", "orders"), _rc(corr))
        assert out == "refuted"

    async def test_uninstrumented_dependency_is_inconclusive(self) -> None:
        corr = CorrelationReport(origin_service="orders")
        out, *_ = await _dependency_unhealthy(_hyp("dependency_failure", "psp-sim"), _rc(corr))
        assert out == "inconclusive"


def test_correlate_orders_onsets_and_finds_preceding_change() -> None:
    ev = [
        _ev(
            "EV-1",
            "error_ratio",
            "gateway",
            {"series": [{"verdict": "degraded", "onset": "2026-12-09T16:02:00Z"}]},
        ),
        _ev(
            "EV-2",
            "error_ratio",
            "orders",
            {"series": [{"verdict": "degraded", "onset": "2026-12-09T16:00:30Z"}]},
        ),
        _ev(
            "EV-3",
            "build_info",
            "orders",
            {"new_versions": ["1.9.0"], "first_seen": {"1.9.0": "2026-12-09T15:57:30Z"}},
        ),
        _ev("EV-4", "latency_p95", "orders", {"series": [{"verdict": "normal", "onset": None}]}),
    ]
    r = correlate(ev, "orders")
    assert r.origin_service == "orders" and [o.service for o in r.onsets] == ["orders", "gateway"]
    assert (
        r.changes_before_onset[0].minutes_before_onset == 3.0 and r.changes_before_onset[0].evidence == "EV-3"
    )
    assert "orders (error_ratio 16:00:30) → gateway (error_ratio 16:02:00)" in r.summary


def test_symptom_log_match_explained_by_specific_signature_is_non_diagnostic() -> None:
    import asyncio
    from types import SimpleNamespace

    from aegis.agents import tribunal

    class RC:
        async def ensure(self, template: str, service: str) -> object:
            return SimpleNamespace(
                key="EV-000001",
                stats={"templates": [{"template": "ERROR timeout acquiring database connection from pool"}]},
            )

    h = SimpleNamespace(fault_class="latency_regression", component="inventory")
    outcome, obs, _, weight = asyncio.run(tribunal._log_signature(h, RC()))  # type: ignore[arg-type]
    assert outcome == "inconclusive" and weight == 0.0
    assert "db_pool_exhaustion" in obs["signature_of"]
