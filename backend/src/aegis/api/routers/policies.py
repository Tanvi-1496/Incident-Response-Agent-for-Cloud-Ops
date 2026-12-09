"""The remediation policy in force: catalogue, tiers, approval rules, scope. Read-only by design.

Policies are code (Python catalogue + Rego, both must allow) and change through review, not through the UI.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from aegis.api.deps import Principal, current_principal
from aegis.core.config import get_settings
from aegis.remediation.catalogue import CATALOGUE
from aegis.security.rbac import APPROVAL_ROLE_FOR_TIER

router = APIRouter(prefix="/api/v1", tags=["policies"])


class ActionPolicy(BaseModel):
    name: str
    title: str
    tier: str
    required_role: str | None
    description: str
    side_effects: str
    reversible: bool
    fixes: list[str]
    params_schema: dict[str, Any]


class Policies(BaseModel):
    actions: list[ActionPolicy]
    approval_ttl_minutes: int
    high_risk_rules: list[str]
    namespaces: list[str]
    services: list[str]
    executor: str
    opa_enforced: bool
    auto_plan_remediation: bool
    recovery_window_s: int
    guarantees: list[str]


@router.get("/policies", response_model=Policies, summary="Remediation policy in force (read-only)")
async def policies(_: Principal = Depends(current_principal)) -> Policies:
    s = get_settings()
    return Policies(
        actions=[
            ActionPolicy(
                name=a.name,
                title=a.title,
                tier=a.tier.value,
                required_role=(r.value if (r := APPROVAL_ROLE_FOR_TIER.get(a.tier.value)) else None),
                description=a.description,
                side_effects=a.side_effects,
                reversible=a.reversible,
                fixes=list(a.fixes),
                params_schema=a.params.model_json_schema(),
            )
            for a in CATALOGUE.values()
        ],
        approval_ttl_minutes=s.approval_ttl_minutes,
        high_risk_rules=[
            "approver must hold the admin role",
            "explicit authorise_high confirmation",
            "a written reason of at least 10 characters",
        ],
        namespaces=list(s.remediation_namespaces),
        services=list(s.remediation_services),
        executor=s.warden_executor,
        opa_enforced=bool(s.warden_opa_url),
        auto_plan_remediation=s.auto_plan_remediation,
        recovery_window_s=s.recovery_window_s,
        guarantees=[
            "Only catalogue actions with schema-valid parameters can be proposed; anything else is refused.",
            "Nothing executes without a human approval from the tier's role, bound to the exact action digest.",
            "Warden re-checks policy and the target's state digest at execution; a changed target is refused.",
            "Targets outside the allowlisted namespaces and services are refused.",
            "Recovery is verified independently against the pre-incident baseline; failure escalates.",
            "Every proposal, decision, execution and rollback is written to the hash-chained audit log.",
        ],
    )
