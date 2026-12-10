"""Shared input types and the fault taxonomy used by every agent."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from aegis.security.injection import spotlight
from aegis.security.redaction import redact_obj

FaultClass = Literal[
    "error_burst",
    "latency_regression",
    "cpu_saturation",
    "memory_leak",
    "db_pool_exhaustion",
    "dependency_failure",
    "crash_loop",
    "deployment_regression",
    "config_change",
    "unknown",
]
Severity = Literal["sev1", "sev2", "sev3", "sev4"]
FocusArea = Literal["infrastructure", "logs", "deployments", "traces"]

# Alert name → most likely fault classes. Used by the offline reasoner and as a prior for the LLM.
ALERT_FAULT_PRIORS: dict[str, list[FaultClass]] = {
    "HighErrorRate": ["error_burst", "deployment_regression", "dependency_failure"],
    "HighLatencyP95": ["latency_regression", "db_pool_exhaustion", "cpu_saturation"],
    "DatabasePoolSaturated": ["db_pool_exhaustion"],
    "HighCPU": ["cpu_saturation"],
    "MemoryGrowth": ["memory_leak"],
    "UpstreamErrors": ["dependency_failure"],
    "ServiceDown": ["crash_loop"],
    "SLOFastBurn": ["error_burst", "latency_regression"],
    "KubePodCrashLooping": ["crash_loop"],
    "KubeContainerOOMKilled": ["memory_leak"],
    # Raised by Sentinel (aegis.sentinel), not by Prometheus rules.
    "AnomalousErrorRate": ["error_burst", "deployment_regression", "dependency_failure"],
    "SLOBudgetBurn": ["error_burst", "deployment_regression", "dependency_failure"],  # slo/forecast.py
    "AnomalousLatency": ["latency_regression", "db_pool_exhaustion", "cpu_saturation"],
    "AnomalousPoolUtilisation": ["db_pool_exhaustion"],
    "AnomalousMemoryGrowth": ["memory_leak"],
    "AnomalousCPU": ["cpu_saturation"],
}


class AlertView(BaseModel):
    alertname: str
    service: str | None = None
    severity: str = "sev3"
    status: str = "firing"
    starts_at: datetime | None = None
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)


class IncidentContext(BaseModel):
    incident_id: str
    key: str
    title: str
    severity: Severity
    service: str | None = None
    namespace: str | None = None
    detected_at: datetime | None = None
    alerts: list[AlertView] = Field(default_factory=list)
    # service -> the services it calls, directly or indirectly (stored topology snapshot; empty when none)
    dependencies: dict[str, list[str]] = Field(default_factory=dict)


def untrusted_json(label: str, value: Any) -> str:
    """Redact then spotlight structured untrusted data for a prompt."""
    return spotlight(label, json.dumps(redact_obj(value), indent=1, default=str, sort_keys=True))


def services_in(ctx: IncidentContext) -> list[str]:
    seen: list[str] = []
    for s in [ctx.service, *(a.service for a in ctx.alerts)]:
        if s and s not in seen:
            seen.append(s)
    return seen
