from itertools import pairwise

import pytest

from aegis.core.errors import InvalidTransition
from aegis.incidents.lifecycle import TRANSITIONS, Status, assert_transition, can_transition


def test_happy_path_is_legal() -> None:
    path = [
        Status.DETECTED,
        Status.TRIAGED,
        Status.INVESTIGATING,
        Status.ROOT_CAUSE_IDENTIFIED,
        Status.REMEDIATION_PROPOSED,
        Status.APPROVAL_PENDING,
        Status.EXECUTING,
        Status.VERIFYING,
        Status.RESOLVED,
    ]
    for a, b in pairwise(path):
        assert can_transition(a, b), f"{a} -> {b}"


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("detected", "resolved"),
        ("resolved", "investigating"),
        ("suppressed", "triaged"),
        ("executing", "resolved"),
    ],
)
def test_illegal_transitions_raise(a: str, b: str) -> None:
    with pytest.raises(InvalidTransition):
        assert_transition(a, b)


def test_every_state_is_reachable_and_table_is_closed() -> None:
    reachable = {Status.DETECTED}
    frontier = [Status.DETECTED]
    while frontier:
        s = frontier.pop()
        for t in TRANSITIONS[s]:
            if t not in reachable:
                reachable.add(t)
                frontier.append(t)
    assert reachable == set(Status)
    assert set(TRANSITIONS) == set(Status)


def test_unknown_states_are_rejected() -> None:
    assert not can_transition("nonsense", "triaged")
