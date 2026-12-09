"""Remediation policy. The rules are written twice, here and in ``policies/aegis/remediation.rego``, and a test
checks they agree on a table of cases. Warden asks OPA when it is configured and falls back to this module; a
disagreement or an OPA error is a deny (fail closed).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

import httpx

from aegis.remediation.catalogue import CATALOGUE, Tier, tier_of

APPROVER_ROLES = {"approver", "admin"}


@dataclass
class Decision:
    allow: bool
    tier: str
    requires_approval: bool
    required_role: str | None
    reasons: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate(inp: dict[str, Any]) -> Decision:
    """``inp``: action, target{namespace,name}, allowed_namespaces, known_services, dry_run, approvals[{role,
    authorise_high, reason}]. The tier always comes from the catalogue, never from the caller."""
    action = inp.get("action", "")
    tier = tier_of(action)
    target = inp.get("target", {})
    reasons: list[str] = []
    if action not in CATALOGUE:
        reasons.append(f"{action!r} is not an allowlisted action")
    if target.get("namespace") not in inp.get("allowed_namespaces", []):
        reasons.append(f"namespace {target.get('namespace')!r} is not allowed")
    if target.get("name") not in inp.get("known_services", []):
        reasons.append(f"{target.get('name')!r} is not a known service")
    if tier is Tier.CRITICAL:
        return Decision(False, tier.value, False, None, reasons or ["critical actions never run"])
    if reasons:
        return Decision(False, tier.value, tier is not Tier.LOW, None, reasons)
    required = {Tier.LOW: None, Tier.MEDIUM: "approver", Tier.HIGH: "admin"}[tier]
    if inp.get("dry_run") or tier is Tier.LOW:
        return Decision(True, tier.value, required is not None, required, [])
    approvals = inp.get("approvals", [])
    if tier is Tier.MEDIUM:
        ok = any(a.get("role") in APPROVER_ROLES for a in approvals)
        why = "needs approval from an approver or admin"
    else:
        ok = any(
            a.get("role") == "admin"
            and a.get("authorise_high") is True
            and len(str(a.get("reason", ""))) >= 10
            for a in approvals
        )
        why = "needs an admin's explicit authorisation with a reason (≥ 10 characters)"
    return Decision(ok, tier.value, True, required, [] if ok else [why])


async def evaluate_opa(url: str, inp: dict[str, Any], timeout_s: float = 3.0) -> Decision:
    """Ask OPA (``data.aegis.remediation.decision``). Raises on transport errors; callers fail closed."""
    async with httpx.AsyncClient(timeout=timeout_s) as c:
        r = await c.post(f"{url}/v1/data/aegis/remediation/decision", json={"input": inp})
        r.raise_for_status()
        d = r.json().get("result")
    if not isinstance(d, dict):
        raise RuntimeError("OPA returned no decision (policy not loaded?)")
    return Decision(
        bool(d.get("allow")),
        str(d.get("tier")),
        bool(d.get("requires_approval")),
        d.get("required_role"),
        sorted(d.get("reasons", [])),
    )


async def decide(inp: dict[str, Any], opa_url: str | None) -> Decision:
    """Both engines must allow. Without OPA, the in-process rules decide alone (and say so)."""
    local = evaluate(inp)
    if not opa_url:
        return local
    try:
        remote = await evaluate_opa(opa_url, inp)
    except Exception as e:  # unreachable, timeout, malformed: fail closed
        return Decision(
            False,
            local.tier,
            local.requires_approval,
            local.required_role,
            [f"OPA unavailable: {type(e).__name__}"],
        )
    if remote.allow != local.allow:
        return Decision(
            False,
            local.tier,
            local.requires_approval,
            local.required_role,
            ["policy engines disagree; denied"],
        )
    return remote
