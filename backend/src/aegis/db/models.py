"""ORM models: the complete AEGIS schema.

Conventions: UUID primary keys; human-readable keys (``INC-0007``, ``EV-000031``) from sequences;
timezone-aware timestamps; JSONB for structured payloads that are validated by Pydantic before storage.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    Sequence,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from aegis.core.clock import utcnow
from aegis.db.base import Base, Timestamped, UUIDPk

incident_seq = Sequence("incident_key_seq", metadata=Base.metadata)
evidence_seq = Sequence("evidence_key_seq", metadata=Base.metadata)
action_seq = Sequence("action_key_seq", metadata=Base.metadata)


# ---------------------------------------------------------------- users & auth
class User(UUIDPk, Timestamped, Base):
    __tablename__ = "users"
    username: Mapped[str] = mapped_column(String(64), unique=True)
    display_name: Mapped[str] = mapped_column(String(128))
    password_hash: Mapped[str] = mapped_column(String(256))
    role: Mapped[str] = mapped_column(String(16))  # viewer | responder | approver | admin
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_login_at: Mapped[datetime | None]


# ---------------------------------------------------------------- incidents
class Incident(UUIDPk, Timestamped, Base):
    __tablename__ = "incidents"
    key: Mapped[str] = mapped_column(String(16), unique=True)
    title: Mapped[str] = mapped_column(String(256))
    summary: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), index=True)
    severity: Mapped[str] = mapped_column(String(8), index=True)
    service: Mapped[str | None] = mapped_column(String(128), index=True)
    namespace: Mapped[str | None] = mapped_column(String(128))
    fault_class: Mapped[str | None] = mapped_column(String(64))
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    mode: Mapped[str] = mapped_column(String(16))
    labels: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    detected_at: Mapped[datetime] = mapped_column(server_default=func.now())
    acknowledged_at: Mapped[datetime | None]
    resolved_at: Mapped[datetime | None]
    fault_started_at: Mapped[datetime | None]  # known only for Proving Ground scenarios
    scenario_id: Mapped[str | None] = mapped_column(String(64))
    root_cause_hypothesis_id: Mapped[uuid.UUID | None]
    tokens_used: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    alert_count: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow, onupdate=utcnow)

    owner: Mapped[User | None] = relationship(lazy="joined")


class Alert(UUIDPk, Base):
    __tablename__ = "alerts"
    incident_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("incidents.id"), index=True)
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    source: Mapped[str] = mapped_column(String(32))  # alertmanager | sentinel | manual | scenario
    alertname: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16))  # firing | resolved
    severity: Mapped[str] = mapped_column(String(8))
    service: Mapped[str | None] = mapped_column(String(128))
    namespace: Mapped[str | None] = mapped_column(String(128))
    labels: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    annotations: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    starts_at: Mapped[datetime]
    ends_at: Mapped[datetime | None]
    received_at: Mapped[datetime] = mapped_column(server_default=func.now())


class IncidentEvent(Base):
    """Append-only timeline. Its ``id`` orders events globally."""

    __tablename__ = "incident_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id"), index=True)
    ts: Mapped[datetime] = mapped_column(server_default=func.now())
    kind: Mapped[str] = mapped_column(String(48))
    actor: Mapped[str] = mapped_column(String(64))
    summary: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class OperatorFeedback(UUIDPk, Timestamped, Base):
    __tablename__ = "operator_feedback"
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id"), index=True)
    target_type: Mapped[str] = mapped_column(String(32))  # hypothesis | action | incident
    target_id: Mapped[uuid.UUID | None]
    verdict: Mapped[str] = mapped_column(String(24))  # agree | disagree | confirm_root_cause
    reason: Mapped[str] = mapped_column(Text)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))


# ---------------------------------------------------------------- evidence & reasoning
class EvidenceItem(UUIDPk, Base):
    __tablename__ = "evidence_items"
    key: Mapped[str] = mapped_column(String(16), unique=True)
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id"), index=True)
    kind: Mapped[str] = mapped_column(
        String(32)
    )  # metric | log | trace | k8s | change | knowledge | anomaly | test
    source: Mapped[str] = mapped_column(
        String(32)
    )  # prometheus | loki | jaeger | kubernetes | aegis | sentinel
    template: Mapped[str | None] = mapped_column(String(64))
    query: Mapped[str] = mapped_column(Text)
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    window_start: Mapped[datetime | None]
    window_end: Mapped[datetime | None]
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    result_digest: Mapped[str] = mapped_column(String(64))
    summary: Mapped[str] = mapped_column(Text)
    captured_by: Mapped[str] = mapped_column(String(32))
    captured_at: Mapped[datetime] = mapped_column(server_default=func.now())
    replay_count: Mapped[int] = mapped_column(Integer, default=0)
    last_replay_digest: Mapped[str | None] = mapped_column(String(64))
    last_replayed_at: Mapped[datetime | None]


class Hypothesis(UUIDPk, Timestamped, Base):
    __tablename__ = "hypotheses"
    __table_args__ = (UniqueConstraint("incident_id", "label"),)
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id"), index=True)
    label: Mapped[str] = mapped_column(String(8))  # H1, H2 …
    round: Mapped[int] = mapped_column(Integer, default=1)
    title: Mapped[str] = mapped_column(String(256))
    statement: Mapped[str] = mapped_column(Text)
    fault_class: Mapped[str] = mapped_column(String(64))
    component: Mapped[str] = mapped_column(String(128))
    prior: Mapped[float] = mapped_column(Float)
    confidence: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(16))  # proposed | survived | refuted | inconclusive
    relation: Mapped[str] = mapped_column(String(24), default="correlated_with")  # or supported_cause
    supporting: Mapped[list[str]] = mapped_column(JSONB, default=list)  # evidence keys
    contradicting: Mapped[list[str]] = mapped_column(JSONB, default=list)
    reasoning: Mapped[str] = mapped_column(Text, default="")

    tests: Mapped[list[FalsificationTest]] = relationship(
        back_populates="hypothesis", order_by="FalsificationTest.created_at", lazy="selectin"
    )


class FalsificationTest(UUIDPk, Timestamped, Base):
    __tablename__ = "falsification_tests"
    hypothesis_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("hypotheses.id"), index=True)
    template: Mapped[str] = mapped_column(String(64))
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    expectation: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    rationale: Mapped[str] = mapped_column(Text)
    outcome: Mapped[str] = mapped_column(String(16), default="pending")  # survived | refuted | inconclusive
    observed: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    evidence_key: Mapped[str | None] = mapped_column(String(16))
    weight: Mapped[float] = mapped_column(Float, default=1.0)

    hypothesis: Mapped[Hypothesis] = relationship(back_populates="tests")


# ---------------------------------------------------------------- remediation
class ActionProposal(UUIDPk, Timestamped, Base):
    __tablename__ = "action_proposals"
    key: Mapped[str] = mapped_column(String(16), unique=True)
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id"), index=True)
    hypothesis_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("hypotheses.id"))
    action_type: Mapped[str] = mapped_column(String(48))
    target: Mapped[dict[str, Any]] = mapped_column(JSONB)
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    rationale: Mapped[str] = mapped_column(Text)
    expected_benefit: Mapped[str] = mapped_column(Text)
    side_effects: Mapped[str] = mapped_column(Text)
    evidence: Mapped[list[str]] = mapped_column(JSONB, default=list)
    rank: Mapped[int] = mapped_column(Integer, default=1)
    risk_tier: Mapped[str | None] = mapped_column(String(16))
    rci: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(24), index=True)
    preflight: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    precondition_hash: Mapped[str | None] = mapped_column(String(64))
    approval_expires_at: Mapped[datetime | None]
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    rollback: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    executed_at: Mapped[datetime | None]
    plan_thread: Mapped[str | None] = mapped_column(String(80))  # remediation graph thread awaiting approval
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=utcnow, onupdate=utcnow)


class Approval(UUIDPk, Timestamped, Base):
    __tablename__ = "approvals"
    action_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("action_proposals.id"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    decision: Mapped[str] = mapped_column(String(16))  # approved | rejected
    reason: Mapped[str] = mapped_column(Text, default="")
    action_digest: Mapped[str] = mapped_column(String(64))


# ---------------------------------------------------------------- audit
class AuditRecord(Base):
    """Hash-chained, append-only audit log. ``hash = sha256(prev_hash + canonical(record))``."""

    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(server_default=func.now())
    actor: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))
    subject: Mapped[str] = mapped_column(String(128))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64), unique=True)


# ---------------------------------------------------------------- agents & LLM
class AgentRun(UUIDPk, Base):
    __tablename__ = "agent_runs"
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id"), index=True)
    agent: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16))  # running | succeeded | failed | skipped
    round: Mapped[int] = mapped_column(Integer, default=1)
    started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    ended_at: Mapped[datetime | None]
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    provider: Mapped[str | None] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(64))
    retries: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    output_summary: Mapped[str | None] = mapped_column(Text)


class ToolCall(UUIDPk, Base):
    __tablename__ = "tool_calls"
    agent_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agent_runs.id"), index=True)
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id"), index=True)
    tool: Mapped[str] = mapped_column(String(64))
    args: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(16))
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    evidence_key: Mapped[str | None] = mapped_column(String(16))
    error: Mapped[str | None] = mapped_column(Text)
    ts: Mapped[datetime] = mapped_column(server_default=func.now())


class LLMCall(UUIDPk, Base):
    __tablename__ = "llm_calls"
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agent_runs.id"), index=True)
    incident_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("incidents.id"), index=True)
    agent: Mapped[str] = mapped_column(String(32))
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(64))
    prompt_hash: Mapped[str] = mapped_column(String(64))
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    error: Mapped[str | None] = mapped_column(Text)
    fallback_from: Mapped[str | None] = mapped_column(String(32))
    ts: Mapped[datetime] = mapped_column(server_default=func.now())


# ---------------------------------------------------------------- change, topology, knowledge
class Change(UUIDPk, Base):
    __tablename__ = "changes"
    ts: Mapped[datetime] = mapped_column(index=True)
    kind: Mapped[str] = mapped_column(String(32))  # deployment | config | scale | image | remediation
    namespace: Mapped[str] = mapped_column(String(128))
    target: Mapped[str] = mapped_column(String(128), index=True)
    revision: Mapped[str | None] = mapped_column(String(64))
    summary: Mapped[str] = mapped_column(Text)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)  # never secret values
    source: Mapped[str] = mapped_column(String(32))
    dedup_key: Mapped[str] = mapped_column(String(128), unique=True)


class TopologySnapshot(UUIDPk, Base):
    __tablename__ = "topology_snapshots"
    ts: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)
    source: Mapped[str] = mapped_column(String(32))
    graph: Mapped[dict[str, Any]] = mapped_column(JSONB)


class KnowledgeDocument(UUIDPk, Timestamped, Base):
    __tablename__ = "knowledge_documents"
    path: Mapped[str] = mapped_column(String(512), unique=True)
    title: Mapped[str] = mapped_column(String(256))
    kind: Mapped[str] = mapped_column(String(32))  # runbook | postmortem | reference | guide
    services: Mapped[list[str]] = mapped_column(JSONB, default=list)
    source_url: Mapped[str | None] = mapped_column(String(512))
    licence: Mapped[str | None] = mapped_column(String(64))
    checksum: Mapped[str] = mapped_column(String(64))
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)


class MemoryItem(UUIDPk, Timestamped, Base):
    """Validated SRE memory: only incidents whose root cause a human confirmed."""

    __tablename__ = "memory_items"
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id"), unique=True)
    fingerprint_text: Mapped[str] = mapped_column(Text)
    fault_class: Mapped[str] = mapped_column(String(64))
    service: Mapped[str | None] = mapped_column(String(128))
    root_cause: Mapped[str] = mapped_column(Text)
    resolution: Mapped[str] = mapped_column(Text)
    action_type: Mapped[str | None] = mapped_column(String(48))
    action_succeeded: Mapped[bool | None] = mapped_column(Boolean)
    confirmed_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))


# ---------------------------------------------------------------- reports & evaluation
class IncidentReport(UUIDPk, Timestamped, Base):
    __tablename__ = "incident_reports"
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # summary | postmortem
    markdown: Mapped[str] = mapped_column(Text)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class ProvingRun(UUIDPk, Timestamped, Base):
    __tablename__ = "proving_runs"
    scenario_id: Mapped[str] = mapped_column(String(64), index=True)
    variant: Mapped[str] = mapped_column(String(24))  # baseline | single_agent | multi_agent | tribunal
    incident_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("incidents.id"))
    status: Mapped[str] = mapped_column(String(16))
    ground_truth: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    scores: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    provider: Mapped[str | None] = mapped_column(String(32))
    batch: Mapped[str | None] = mapped_column(String(64), index=True)
    finished_at: Mapped[datetime | None]


Index("ix_incident_events_incident_id_id", IncidentEvent.incident_id, IncidentEvent.id)
