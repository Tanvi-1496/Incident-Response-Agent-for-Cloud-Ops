"""The remediation action catalogue: the only actions AEGIS can ever run.

Anything not listed here is CRITICAL and blocked. Parameters are validated by strict Pydantic models
(unknown fields rejected), so a proposal cannot smuggle extra arguments into an executor.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class Tier(StrEnum):
    LOW = "LOW"  # read-only: may run automatically
    MEDIUM = "MEDIUM"  # changes state, reversible: needs an approver
    HIGH = "HIGH"  # changes what is deployed: needs an admin's explicit authorisation
    CRITICAL = "CRITICAL"  # never runs


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class NoParams(_Strict):
    pass


class ScaleParams(_Strict):
    replicas: int = Field(ge=1, le=10)


class RollbackParams(_Strict):
    # None = the previous revision. Explicit revisions are bounded to keep typos from reaching the cluster.
    to_revision: int | None = Field(default=None, ge=1, le=1000)


@dataclass(frozen=True)
class ActionSpec:
    name: str
    tier: Tier
    params: type[_Strict]
    title: str
    description: str
    side_effects: str
    reversible: bool
    # Signals that must recover for the action to count as having worked (catalogue template names).
    fixes: tuple[str, ...] = field(default_factory=tuple)


CATALOGUE: dict[str, ActionSpec] = {
    a.name: a
    for a in (
        ActionSpec(
            "collect_diagnostics",
            Tier.LOW,
            NoParams,
            "Collect diagnostics",
            "Read health, readiness and version from the workload. Changes nothing.",
            "None.",
            reversible=True,
        ),
        ActionSpec(
            "rollout_restart",
            Tier.MEDIUM,
            NoParams,
            "Rolling restart",
            "Restart the workload's processes one at a time, releasing leaked connections and memory.",
            "In-flight requests on a restarting instance may fail; caches are cold for a short time.",
            reversible=True,
            fixes=("db_pool_utilisation", "memory_rss", "error_ratio", "latency_p95"),
        ),
        ActionSpec(
            "scale_replicas",
            Tier.MEDIUM,
            ScaleParams,
            "Scale replicas",
            "Change the number of replicas from 1 to 10.",
            "More replicas use more resources and more database connections.",
            reversible=True,
            fixes=("cpu_usage", "latency_p95", "error_ratio"),
        ),
        ActionSpec(
            "rollback_deployment",
            Tier.HIGH,
            RollbackParams,
            "Roll back deployment",
            "Return the workload to its previous (or a named) revision.",
            "Any fix shipped in the rolled-back revision is lost until it is redeployed.",
            reversible=True,
            fixes=("error_ratio", "latency_p95"),
        ),
    )
}

_NAME = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")


class ActionRejected(ValueError):
    """The proposal is not a valid catalogue action. Never reaches policy or an executor."""


def tier_of(action: str) -> Tier:
    spec = CATALOGUE.get(action)
    return spec.tier if spec else Tier.CRITICAL


def validate(
    action: str, target: dict[str, Any], params: dict[str, Any]
) -> tuple[ActionSpec, dict[str, Any]]:
    """Validate an action proposal; returns the spec and the normalised parameters."""
    spec = CATALOGUE.get(action)
    if spec is None:
        raise ActionRejected(f"{action!r} is not an allowlisted action")
    if set(target) - {"namespace", "kind", "name"}:
        raise ActionRejected("target has unexpected fields")
    if target.get("kind", "deployment") != "deployment":
        raise ActionRejected("only deployments can be targeted")
    for k in ("namespace", "name"):
        if not isinstance(target.get(k), str) or not _NAME.fullmatch(target[k]):
            raise ActionRejected(f"target {k} is missing or invalid")
    try:
        clean = spec.params.model_validate(params).model_dump()
    except ValidationError as e:
        raise ActionRejected(f"invalid parameters for {action}: {e.errors()[0]['msg']}") from e
    return spec, clean
