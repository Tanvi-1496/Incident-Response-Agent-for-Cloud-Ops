"""Pydantic models for alerts and incidents (API and internal)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Severity = Literal["sev1", "sev2", "sev3", "sev4"]


class AlertEvent(BaseModel):
    """Normalised alert, whatever its source."""

    source: Literal["alertmanager", "sentinel", "manual", "scenario"]
    alertname: str = Field(max_length=128)
    status: Literal["firing", "resolved"] = "firing"
    severity: Severity = "sev3"
    service: str | None = Field(default=None, max_length=128)
    namespace: str | None = Field(default=None, max_length=128)
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)
    starts_at: datetime
    ends_at: datetime | None = None
    fingerprint: str = ""


# ----- Alertmanager webhook payload (https://prometheus.io/docs/alerting/latest/configuration/#webhook_config)
class AMAlert(BaseModel):
    status: str
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)
    startsAt: datetime  # noqa: N815 - external schema
    endsAt: datetime | None = None  # noqa: N815
    fingerprint: str | None = None


class AlertmanagerPayload(BaseModel):
    model_config = ConfigDict(extra="allow")
    version: str | None = None
    status: str
    receiver: str | None = None
    alerts: list[AMAlert] = Field(max_length=500)


class ManualAlertIn(BaseModel):
    alertname: str = Field(min_length=1, max_length=128)
    severity: Severity = "sev3"
    service: str = Field(min_length=1, max_length=128)
    namespace: str = "meridian"
    summary: str = Field(default="", max_length=2000)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    username: str
    display_name: str
    role: str


class IncidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    key: str
    title: str
    summary: str | None
    status: str
    severity: str
    service: str | None
    namespace: str | None
    fault_class: str | None
    mode: str
    labels: dict[str, Any]
    owner: UserOut | None
    detected_at: datetime
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    fault_started_at: datetime | None
    scenario_id: str | None
    tokens_used: int
    cost_usd: float
    alert_count: int
    created_at: datetime
    updated_at: datetime
    budget_tokens: int = 0


class IncidentEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    ts: datetime
    kind: str
    actor: str
    summary: str
    payload: dict[str, Any]


class AlertOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    alertname: str
    source: str
    status: str
    severity: str
    service: str | None
    labels: dict[str, Any]
    annotations: dict[str, Any]
    starts_at: datetime
    received_at: datetime


class TransitionIn(BaseModel):
    to: str
    reason: str = Field(default="", max_length=2000)


class FeedbackIn(BaseModel):
    target_type: Literal["hypothesis", "action", "incident"]
    target_id: uuid.UUID | None = None
    verdict: Literal["agree", "disagree", "confirm_root_cause"]
    reason: str = Field(min_length=3, max_length=4000)


class Page[T](BaseModel):
    items: list[T]
    total: int
