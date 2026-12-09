"""Catalogue validation and policy: every boundary, and parity between Python and OPA (when OPA is reachable)."""

from __future__ import annotations

import os
from typing import Any

import httpx
import pytest

from aegis.remediation.catalogue import ActionRejected, Tier, tier_of, validate
from aegis.remediation.policy import decide, evaluate, evaluate_opa

T = {"namespace": "meridian", "name": "inventory"}


def test_catalogue_validates_strictly() -> None:
    spec, p = validate("scale_replicas", T, {"replicas": 3})
    assert spec.tier is Tier.MEDIUM and p == {"replicas": 3}
    for action, target, params in [
        ("kubectl_exec", T, {}),  # not allowlisted
        ("scale_replicas", T, {"replicas": 0}),  # out of range
        ("scale_replicas", T, {"replicas": 3, "command": "rm -rf /"}),  # extra field smuggled in
        ("rollout_restart", {"namespace": "meridian", "name": "Inventory; rm"}, {}),  # invalid name
        ("rollout_restart", {"namespace": "meridian", "name": "x", "kind": "daemonset"}, {}),  # wrong kind
        ("rollout_restart", {"namespace": "meridian", "name": "x", "selector": "*"}, {}),  # unexpected field
        ("rollback_deployment", T, {"to_revision": "1; drop"}),
    ]:
        with pytest.raises(ActionRejected):
            validate(action, target, params)
    assert tier_of("anything_else") is Tier.CRITICAL


CASES: list[tuple[dict[str, Any], bool]] = [
    ({"action": "collect_diagnostics"}, True),
    ({"action": "rollout_restart"}, False),
    ({"action": "rollout_restart", "approvals": [{"role": "approver"}]}, True),
    ({"action": "rollout_restart", "approvals": [{"role": "responder"}]}, False),
    ({"action": "rollout_restart", "dry_run": True}, True),
    ({"action": "scale_replicas", "approvals": [{"role": "admin"}]}, True),
    ({"action": "rollback_deployment", "approvals": [{"role": "approver"}]}, False),
    (
        {
            "action": "rollback_deployment",
            "approvals": [{"role": "admin", "authorise_high": True, "reason": "short"}],
        },
        False,
    ),
    (
        {
            "action": "rollback_deployment",
            "approvals": [{"role": "admin", "authorise_high": True, "reason": "bad release confirmed"}],
        },
        True,
    ),
    (
        {
            "action": "delete_namespace",
            "approvals": [{"role": "admin", "authorise_high": True, "reason": "x" * 20}],
        },
        False,
    ),
    (
        {
            "action": "rollout_restart",
            "dry_run": True,
            "target": {"namespace": "kube-system", "name": "inventory"},
        },
        False,
    ),
    ({"action": "collect_diagnostics", "target": {"namespace": "meridian", "name": "psp-sim"}}, False),
]


def _inp(case: dict[str, Any]) -> dict[str, Any]:
    return {
        "target": T,
        "allowed_namespaces": ["meridian"],
        "known_services": ["inventory", "orders"],
        "approvals": [],
        **case,
    }


@pytest.mark.parametrize(("case", "allowed"), CASES)
def test_policy_table(case: dict[str, Any], allowed: bool) -> None:
    d = evaluate(_inp(case))
    assert d.allow is allowed, d.reasons
    if not allowed:
        assert d.reasons


OPA = os.environ.get("AEGIS_TEST_OPA_URL")


@pytest.mark.skipif(not OPA, reason="set AEGIS_TEST_OPA_URL to check OPA parity")
@pytest.mark.parametrize(("case", "allowed"), CASES)
async def test_opa_agrees_with_python(case: dict[str, Any], allowed: bool) -> None:
    assert OPA
    remote = await evaluate_opa(OPA, _inp(case))
    local = evaluate(_inp(case))
    assert (remote.allow, remote.tier, remote.requires_approval) == (
        local.allow,
        local.tier,
        local.requires_approval,
    )
    assert remote.allow is allowed


async def test_unreachable_opa_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    async def boom(*a: Any, **k: Any) -> Any:
        raise httpx.ConnectError("down")

    monkeypatch.setattr("aegis.remediation.policy.evaluate_opa", boom)
    d = await decide(_inp({"action": "collect_diagnostics"}), "http://127.0.0.1:9")
    assert not d.allow and "OPA unavailable" in d.reasons[0]
