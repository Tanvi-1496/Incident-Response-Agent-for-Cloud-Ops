"""Incident lifecycle state machine (table-driven).

Only the transitions listed here are legal. The orchestrator, API and UI all go through
``assert_transition``; nothing else may change ``Incident.status``.
"""

from __future__ import annotations

from enum import StrEnum

from aegis.core.errors import InvalidTransition


class Status(StrEnum):
    DETECTED = "detected"
    TRIAGED = "triaged"
    INVESTIGATING = "investigating"
    ROOT_CAUSE_IDENTIFIED = "root_cause_identified"
    REMEDIATION_PROPOSED = "remediation_proposed"
    APPROVAL_PENDING = "approval_pending"
    EXECUTING = "executing"
    VERIFYING = "verifying"
    RESOLVED = "resolved"
    SUPPRESSED = "suppressed"
    ESCALATED = "escalated"
    FAILED = "failed"
    REOPENED = "reopened"


S = Status

TRANSITIONS: dict[Status, frozenset[Status]] = {
    S.DETECTED: frozenset({S.TRIAGED, S.SUPPRESSED, S.FAILED}),
    S.TRIAGED: frozenset({S.INVESTIGATING, S.ESCALATED, S.FAILED}),
    S.INVESTIGATING: frozenset({S.ROOT_CAUSE_IDENTIFIED, S.ESCALATED, S.FAILED}),
    S.ROOT_CAUSE_IDENTIFIED: frozenset({S.REMEDIATION_PROPOSED, S.ESCALATED, S.RESOLVED}),
    S.REMEDIATION_PROPOSED: frozenset({S.APPROVAL_PENDING, S.EXECUTING, S.ESCALATED, S.RESOLVED}),
    S.APPROVAL_PENDING: frozenset({S.EXECUTING, S.REMEDIATION_PROPOSED, S.ESCALATED}),
    S.EXECUTING: frozenset({S.VERIFYING, S.FAILED}),
    S.VERIFYING: frozenset({S.RESOLVED, S.REMEDIATION_PROPOSED, S.ESCALATED}),
    S.ESCALATED: frozenset({S.INVESTIGATING, S.RESOLVED}),
    S.FAILED: frozenset({S.INVESTIGATING, S.RESOLVED}),
    S.RESOLVED: frozenset({S.REOPENED}),
    S.REOPENED: frozenset({S.INVESTIGATING}),
    S.SUPPRESSED: frozenset(),
}

OPEN_STATES = frozenset(set(Status) - {S.RESOLVED, S.SUPPRESSED})
TERMINAL_STATES = frozenset({S.RESOLVED, S.SUPPRESSED})


def can_transition(current: str, target: str) -> bool:
    try:
        return Status(target) in TRANSITIONS[Status(current)]
    except ValueError:
        return False


def assert_transition(current: str, target: str) -> None:
    if not can_transition(current, target):
        raise InvalidTransition(
            f"Illegal incident transition {current} → {target}",
            details={"from": current, "to": target, "allowed": sorted(TRANSITIONS.get(Status(current), []))},
        )
