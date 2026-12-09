"""Service topology from trace dependencies: parsing untrusted input, dependencies, blast radius."""

from __future__ import annotations

from aegis.topology.graph import Topology

# Shape and values from the live Meridian stack (Jaeger /api/dependencies), self-calls included.
LIVE = [
    {"parent": "orders", "child": "inventory", "callCount": 2075},
    {"parent": "orders", "child": "payments", "callCount": 2043},
    {"parent": "orders", "child": "orders", "callCount": 12398},
    {"parent": "gateway", "child": "catalog", "callCount": 5524},
    {"parent": "gateway", "child": "orders", "callCount": 2076},
    {"parent": "payments", "child": "psp-sim", "callCount": 2043},
]


def test_self_calls_dropped_and_services_listed() -> None:
    t = Topology.from_pairs(LIVE)
    assert len(t.edges) == 5
    assert t.services() == ["catalog", "gateway", "inventory", "orders", "payments", "psp-sim"]


def test_dependencies_and_blast_radius_with_hops() -> None:
    t = Topology.from_pairs(LIVE)
    assert t.dependencies("gateway") == {
        "catalog": 1,
        "orders": 1,
        "inventory": 2,
        "payments": 2,
        "psp-sim": 3,
    }
    assert t.dependants("inventory") == {"orders": 1, "gateway": 2}  # blast radius of an inventory fault
    assert t.dependants("gateway") == {}
    assert t.depends_on("gateway", "inventory") and not t.depends_on("inventory", "orders")


def test_untrusted_input_is_sanitised() -> None:
    t = Topology.from_pairs(
        [
            {"parent": "a", "child": "b", "callCount": 3},
            {"parent": "a", "child": "b", "callCount": "2"},  # duplicate: summed
            {"parent": "a; rm -rf /", "child": "b"},  # not a service name
            {"parent": "c", "child": "<script>", "callCount": 1},
            {"parent": "c", "child": "d", "callCount": "lots"},  # bad count → 0, edge kept
            {"child": "e"},
        ]
    )
    assert [(e.caller, e.callee, e.calls) for e in t.edges] == [("a", "b", 5), ("c", "d", 0)]


def test_cycles_terminate_and_round_trip() -> None:
    t = Topology.from_pairs([{"parent": "a", "child": "b"}, {"parent": "b", "child": "a"}])
    assert t.dependencies("a") == {"b": 1}
    assert Topology.from_dict(t.to_dict()).edges == t.edges
