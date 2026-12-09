"""Hypothesis Tribunal: try to falsify every hypothesis, then update confidence from what survived.

1. The Verification agent chooses falsification tests for each hypothesis from a fixed catalogue (it cannot
   invent tests or queries; the schema only admits catalogue names).
2. A deterministic runner executes each test against the Evidence Ledger, collecting extra evidence through the
   query catalogue when a test needs it.
3. Confidence moves in log-odds: a survived test raises it, a refuted one lowers it sharply, an inconclusive one
   leaves it. Refuted hypotheses stay on record with the test that refuted them.
"""

from __future__ import annotations

import math
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from aegis.agents.context import IncidentContext
from aegis.agents.correlation import CorrelationReport
from aegis.agents.rca import SYMPTOM_CLASSES, RCAOutput
from aegis.agents.specialists import _LOG_SIGNATURES
from aegis.llm import LLMRequest
from aegis.telemetry.evidence import Evidence, EvidenceCollector

TestName = Literal[
    "origin_first",
    "change_precedes_onset",
    "direct_signal_degraded",
    "log_signature_matches",
    "dependency_itself_unhealthy",
]
Outcome = Literal["survived", "refuted", "inconclusive"]

TEST_DESCRIPTIONS: dict[str, str] = {
    "origin_first": "The hypothesised component degraded first: no other service shows an onset more than 60 s "
    "earlier.",
    "change_precedes_onset": "A recorded change to the component happened within 30 minutes before the first "
    "symptom onset (not after it).",
    "direct_signal_degraded": "The metric that directly measures the hypothesised mechanism (pool use, CPU, "
    "memory, availability, latency) is degraded on the component.",
    "log_signature_matches": "The component's error logs contain the signature typical of this failure mode.",
    "dependency_itself_unhealthy": "The blamed dependency's own error ratio is degraded; a healthy dependency "
    "refutes the hypothesis.",
}
APPLIES_TO: dict[str, frozenset[str]] = {
    "origin_first": frozenset({"*"}),
    "change_precedes_onset": frozenset({"deployment_regression", "config_change"}),
    "direct_signal_degraded": frozenset(
        {"db_pool_exhaustion", "cpu_saturation", "memory_leak", "crash_loop", "latency_regression"}
    ),
    "log_signature_matches": frozenset(
        {
            "deployment_regression",
            "config_change",
            "db_pool_exhaustion",
            "memory_leak",
            "dependency_failure",
            "latency_regression",
        }
    ),
    "dependency_itself_unhealthy": frozenset({"dependency_failure"}),
}
DIRECT_SIGNAL = {
    "db_pool_exhaustion": "db_pool_utilisation",
    "cpu_saturation": "cpu_usage",
    "memory_leak": "memory_rss",
    "crash_loop": "availability",
    "latency_regression": "latency_p95",
}
# Likelihood ratios in log space. Refutation weighs more than survival: one clean counter-example matters more
# than one more agreeing signal.
LOG_LR = {"survived": math.log(4.0), "refuted": -math.log(10.0), "inconclusive": 0.0}
MAX_CONFIDENCE = 0.95


def applicable(test: str, fault_class: str) -> bool:
    a = APPLIES_TO.get(test, frozenset())
    return "*" in a or fault_class in a


class PlannedTest(BaseModel):
    hypothesis: str = Field(description="Hypothesis label, e.g. H1.")
    test: TestName
    rationale: str = Field(max_length=300)


class VerificationPlan(BaseModel):
    tests: list[PlannedTest] = Field(min_length=1, max_length=20)


SYSTEM = """You are the Verification agent of AEGIS. Your job is to try to prove each hypothesis wrong.
For every hypothesis, choose the falsification tests from the catalogue whose failure would refute it. Choose
only tests that apply to the hypothesis's fault class. Prefer tests that could clearly fail. Give a one-sentence
rationale per test. You cannot run anything yourself: a deterministic runner executes the tests you choose."""


def heuristic_plan(rca: RCAOutput, labels: list[str]) -> VerificationPlan:
    tests: list[PlannedTest] = []
    for label, h in zip(labels, rca.hypotheses, strict=True):
        for name in TEST_DESCRIPTIONS:
            if applicable(name, h.fault_class):
                tests.append(
                    PlannedTest(
                        hypothesis=label,
                        test=name,  # type: ignore[arg-type]
                        rationale=TEST_DESCRIPTIONS[name][:300],
                    )
                )
    return VerificationPlan(tests=tests[:20])


def plan_request(ctx: IncidentContext, rca: RCAOutput, labels: list[str]) -> LLMRequest[VerificationPlan]:
    hyps = [
        {
            "label": lb,
            "fault_class": h.fault_class,
            "component": h.component,
            "title": h.title,
            "applicable_tests": [t for t in TEST_DESCRIPTIONS if applicable(t, h.fault_class)],
        }
        for lb, h in zip(labels, rca.hypotheses, strict=True)
    ]
    user = f"Incident {ctx.key}: {ctx.title}\nHypotheses: {hyps}\n\nTest catalogue:\n" + "\n".join(
        f"- {k}: {v}" for k, v in TEST_DESCRIPTIONS.items()
    )
    return LLMRequest(
        agent="verification",
        system=SYSTEM,
        user=user,
        schema=VerificationPlan,
        tier="fast",
        max_output_tokens=2000,
        heuristic=lambda: heuristic_plan(rca, labels),
        incident_id=ctx.incident_id,
    )


def sanitise_plan(plan: VerificationPlan, rca: RCAOutput, labels: list[str]) -> list[PlannedTest]:
    """Keep only applicable tests on real hypotheses; always include origin_first for every hypothesis."""
    by_label = dict(zip(labels, rca.hypotheses, strict=True))
    seen: set[tuple[str, str]] = set()
    out: list[PlannedTest] = []
    for t in plan.tests:
        h = by_label.get(t.hypothesis)
        if h is None or not applicable(t.test, h.fault_class) or (t.hypothesis, t.test) in seen:
            continue
        seen.add((t.hypothesis, t.test))
        out.append(t)
    for lb in labels:
        if (lb, "origin_first") not in seen:
            out.append(
                PlannedTest(hypothesis=lb, test="origin_first", rationale=TEST_DESCRIPTIONS["origin_first"])
            )
    return out


@dataclass
class FalsificationResult:
    hypothesis: str
    test: str
    outcome: Outcome
    observed: dict[str, Any]
    cited: list[str]
    rationale: str
    weight: float = 1.0
    evidence_key: str | None = None


@dataclass
class RunContext:
    evidence: list[Evidence]
    corr: CorrelationReport
    collector: EvidenceCollector
    window: dict[str, datetime]
    known_services: set[str]
    extra: list[Evidence] = field(default_factory=list)

    def find(self, template: str, service: str) -> Evidence | None:
        for e in [*self.evidence, *self.extra]:
            if e.template == template and e.params.get("service") == service:
                return e
        return None

    async def ensure(self, template: str, service: str) -> Evidence | None:
        e = self.find(template, service)
        if e is None and service in self.known_services:
            e = await self.collector.collect(
                template,
                {"service": service},
                self.window["start"],
                self.window["end"],
                self.window["anchor"],
            )
            if e is not None:
                self.extra.append(e)
        return e


Runner = Callable[[Any, RunContext], Awaitable[tuple[Outcome, dict[str, Any], list[str], float]]]


async def _origin_first(h: Any, rc: RunContext) -> tuple[Outcome, dict[str, Any], list[str], float]:
    onsets = rc.corr.onsets
    mine = [o for o in onsets if o.service == h.component]
    others = [o for o in onsets if o.service != h.component]
    if not onsets:
        return "inconclusive", {"reason": "no measurable onset"}, [], 1.0
    if not mine:
        # Dependencies outside the observed services (a database, an external PSP) have no onset of their own.
        if h.component not in rc.known_services:
            return "inconclusive", {"reason": f"{h.component} is not directly observed"}, [], 1.0
        return (
            "refuted",
            {"reason": f"{h.component} shows no degraded signal", "first": onsets[0].model_dump(mode="json")},
            [onsets[0].evidence],
            1.0,
        )
    first_mine = min(o.onset for o in mine)
    earlier = [o for o in others if (first_mine - o.onset).total_seconds() > 60]
    cited = [mine[0].evidence, *(o.evidence for o in earlier[:2])]
    if earlier:
        return (
            "refuted",
            {
                "component_onset": first_mine.isoformat(),
                "earlier": [o.model_dump(mode="json") for o in earlier[:3]],
            },
            cited,
            1.0,
        )
    return (
        "survived",
        {"component_onset": first_mine.isoformat(), "services_observed": sorted({o.service for o in onsets})},
        cited,
        1.0,
    )


async def _change_precedes(h: Any, rc: RunContext) -> tuple[Outcome, dict[str, Any], list[str], float]:
    mine = [c for c in rc.corr.changes_before_onset if c.service == h.component]
    before = [c for c in mine if 0 < c.minutes_before_onset <= 30]
    if before:
        c = before[0]
        return (
            "survived",
            {"change": c.what, "minutes_before_onset": c.minutes_before_onset},
            [c.evidence],
            1.5,
        )
    keys = [e.key for e in (rc.find("build_info", h.component), rc.find("recent_changes", h.component)) if e]
    if mine:
        return (
            "refuted",
            {
                "reason": "the only changes happened after the onset",
                "changes": [c.model_dump(mode="json") for c in mine],
            },
            keys,
            1.5,
        )
    if not keys:
        return "inconclusive", {"reason": "no change data for the component"}, [], 1.0
    return "refuted", {"reason": "no change to the component in the 30 minutes before onset"}, keys, 1.5


async def _direct_signal(h: Any, rc: RunContext) -> tuple[Outcome, dict[str, Any], list[str], float]:
    tpl = DIRECT_SIGNAL.get(h.fault_class)
    if h.fault_class in SYMPTOM_CLASSES:
        # "Latency is high" restates the alert that opened the incident: it cannot tell a symptom-level
        # explanation apart from the mechanisms that would produce the same symptom.
        e = rc.find(tpl, h.component) if tpl else None
        return (
            "inconclusive",
            {"reason": "the signal restates the alert; it does not test a mechanism", "diagnostic": False},
            [e.key] if e else [],
            0.0,
        )
    if tpl is None:
        return "inconclusive", {"reason": "no direct signal for this fault class"}, [], 1.0
    e = await rc.ensure(tpl, h.component)
    if e is None or e.verdict in ("no_data", "no_baseline"):
        return "inconclusive", {"reason": f"{tpl} unavailable for {h.component}"}, [e.key] if e else [], 1.0
    obs = {"signal": tpl, "summary": e.summary, "verdict": e.verdict}
    return ("survived" if e.verdict == "degraded" else "refuted"), obs, [e.key], 1.2


async def _log_signature(h: Any, rc: RunContext) -> tuple[Outcome, dict[str, Any], list[str], float]:
    e = await rc.ensure("error_logs", h.component)
    if e is None or not e.stats.get("templates"):
        return "inconclusive", {"reason": f"no error logs for {h.component}"}, [e.key] if e else [], 1.0
    text = " ".join(t["template"] for t in e.stats["templates"]).lower()
    needles = [n for ns, f in _LOG_SIGNATURES if f == h.fault_class for n in ns]
    hit = [n for n in needles if n in text]
    specific = sorted(
        {f for ns, f in _LOG_SIGNATURES if f not in SYMPTOM_CLASSES and any(n in text for n in ns)}
    )
    if hit and h.fault_class in SYMPTOM_CLASSES and specific:
        # "timeout acquiring database connection" matches "timeout", but it is a pool-exhaustion line:
        # a symptom-level match on a line that a specific mechanism explains tells us nothing.
        return (
            "inconclusive",
            {
                "reason": "the matching lines are explained by a more specific signature",
                "signature_of": specific[:2],
                "diagnostic": False,
            },
            [e.key],
            0.0,
        )
    if hit:
        return (
            "survived",
            {"matched": hit[:3], "pattern": e.stats["templates"][0]["template"][:200]},
            [e.key],
            1.0,
        )
    # Logs exist but say something else: weak evidence against.
    other = [f for ns, f in _LOG_SIGNATURES if any(n in text for n in ns)]
    return (
        ("refuted" if other else "inconclusive"),
        {
            "reason": "error logs show a different signature",
            "signature_of": other[:2],
            "pattern": e.stats["templates"][0]["template"][:200],
        },
        [e.key],
        0.6,
    )


async def _dependency_unhealthy(h: Any, rc: RunContext) -> tuple[Outcome, dict[str, Any], list[str], float]:
    if rc.corr.origin_service and h.component == rc.corr.origin_service:
        return (
            "refuted",
            {"reason": f"{h.component} is the failing service itself, not a dependency of it"},
            [],
            1.0,
        )
    if h.component not in rc.known_services:
        return (
            "inconclusive",
            {"reason": f"{h.component} is not instrumented; cannot check it directly"},
            [],
            1.0,
        )
    e = await rc.ensure("error_ratio", h.component)
    if e is None or e.verdict in ("no_data", "no_baseline"):
        return "inconclusive", {"reason": "dependency error ratio unavailable"}, [e.key] if e else [], 1.0
    return ("survived" if e.verdict == "degraded" else "refuted"), {"summary": e.summary}, [e.key], 1.2


RUNNERS: dict[str, Runner] = {
    "origin_first": _origin_first,
    "change_precedes_onset": _change_precedes,
    "direct_signal_degraded": _direct_signal,
    "log_signature_matches": _log_signature,
    "dependency_itself_unhealthy": _dependency_unhealthy,
}


def mark_non_diagnostic(results: dict[str, list[FalsificationResult]]) -> None:
    """A test with the same outcome under every hypothesis that ran it cannot tell them apart.

    Its likelihood ratio is 1, so its weight becomes 0: it is shown, but it moves no confidence.
    """
    by_test: dict[str, list[FalsificationResult]] = {}
    for rs in results.values():
        for r in rs:
            by_test.setdefault(r.test, []).append(r)
    for rs in by_test.values():
        if len(rs) >= 2 and len({r.outcome for r in rs}) == 1 and len(results) == len(rs):
            for r in rs:
                r.weight = 0.0
                r.observed = {**r.observed, "diagnostic": False}


def update_confidence(prior: float, results: list[FalsificationResult]) -> tuple[float, str]:
    p = min(max(prior, 0.01), 0.99)
    logit = math.log(p / (1 - p)) + sum(LOG_LR[r.outcome] * r.weight for r in results)
    conf = 1 / (1 + math.exp(-logit))
    if any(r.outcome == "refuted" and r.weight >= 1.0 for r in results):
        status = "refuted"
    elif any(r.outcome == "survived" and r.weight > 0 for r in results):
        status = "survived"
    else:
        status = "inconclusive"
    return conf, status


def normalise(confidences: dict[str, float]) -> dict[str, float]:
    """Cap the total belief so some mass always remains for causes nobody proposed."""
    total = sum(confidences.values())
    if total <= MAX_CONFIDENCE:
        return {k: round(v, 4) for k, v in confidences.items()}
    return {k: round(v * MAX_CONFIDENCE / total, 4) for k, v in confidences.items()}
