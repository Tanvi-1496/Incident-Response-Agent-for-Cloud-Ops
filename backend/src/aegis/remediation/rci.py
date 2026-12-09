"""Remediation Confidence Index (RCI): how confident AEGIS is that *this action* will resolve *this incident*.

A weighted score from five components, each returned with its value and the reason for it, so the number is
never shown without its explanation. Weights are fixed and documented (docs/remediation.md), not learned.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

WEIGHTS = {"diagnosis": 0.35, "fit": 0.20, "risk": 0.15, "preflight": 0.20, "history": 0.10}
_RISK = {"LOW": 1.0, "MEDIUM": 0.75, "HIGH": 0.45, "CRITICAL": 0.0}


@dataclass
class Component:
    name: str
    value: float  # 0..1
    weight: float
    reason: str


def compute(
    *,
    hypothesis_confidence: float,
    hypothesis_status: str,
    action: str,
    tier: str,
    fault_class: str,
    runbook_actions: list[str],
    baseline_actions: list[str],
    preflight_ok: bool | None,
    history: list[bool],
) -> dict[str, Any]:
    comps: list[Component] = []
    diag = hypothesis_confidence if hypothesis_status == "survived" else hypothesis_confidence * 0.5
    comps.append(
        Component(
            "diagnosis",
            diag,
            WEIGHTS["diagnosis"],
            f"root cause at {hypothesis_confidence:.0%}"
            + ("" if hypothesis_status == "survived" else f", status {hypothesis_status} (halved)"),
        )
    )
    in_runbook, in_base = action in runbook_actions, action in baseline_actions
    fit = 1.0 if in_runbook and in_base else 0.7 if (in_runbook or in_base) else 0.2
    comps.append(
        Component(
            "fit",
            fit,
            WEIGHTS["fit"],
            ("listed by the cited runbook" if in_runbook else "not in the cited runbooks")
            + ("; standard response to " if in_base else "; not a standard response to ")
            + fault_class.replace("_", " "),
        )
    )
    comps.append(Component("risk", _RISK.get(tier, 0.0), WEIGHTS["risk"], f"{tier} risk tier"))
    pf = 0.5 if preflight_ok is None else 1.0 if preflight_ok else 0.0
    comps.append(
        Component(
            "preflight",
            pf,
            WEIGHTS["preflight"],
            "pre-flight not run yet"
            if preflight_ok is None
            else "all pre-flight checks passed"
            if preflight_ok
            else "pre-flight failed",
        )
    )
    # Laplace-smoothed success rate of this action for this fault class in validated memory.
    succ = sum(history)
    hist = (succ + 1) / (len(history) + 2)
    comps.append(
        Component(
            "history",
            hist,
            WEIGHTS["history"],
            f"{succ}/{len(history)} past confirmed incidents of this kind resolved by it"
            if history
            else "no confirmed history (neutral prior)",
        )
    )
    score = sum(c.value * c.weight for c in comps)
    if preflight_ok is False:
        score = min(score, 0.2)  # an action that fails pre-flight cannot be recommended
    return {
        "score": round(100 * score),
        "band": "high" if score >= 0.75 else "medium" if score >= 0.5 else "low",
        "components": [asdict(c) | {"value": round(c.value, 3)} for c in comps],
    }
