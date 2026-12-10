"""Incident domain service: ingestion, deduplication, grouping, transitions and the timeline.

Every state change goes through ``transition`` which (1) validates against the lifecycle table,
(2) writes a timeline event, (3) appends to the audit chain and (4) publishes a UI event.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from aegis.audit.chain import append_audit
from aegis.core.clock import utcnow
from aegis.core.config import get_settings
from aegis.core.errors import ConflictError, NotFoundError
from aegis.core.hashing import sha256_of
from aegis.core.logging import get_logger
from aegis.db.models import Alert, Incident, IncidentEvent, incident_seq
from aegis.events import bus
from aegis.incidents.lifecycle import OPEN_STATES, TERMINAL_STATES, Status, assert_transition
from aegis.incidents.schemas import AlertEvent
from aegis.security.redaction import redact_obj

log = get_logger(__name__)

# Labels that change between occurrences of the same problem and must not affect the fingerprint.
_VOLATILE_LABELS = {"pod", "instance", "pod_template_hash", "container_id", "endpoint", "uid", "replica"}
DEDUP_WINDOW = timedelta(minutes=30)
SEVERITY_ORDER = {"sev1": 1, "sev2": 2, "sev3": 3, "sev4": 4}


def fingerprint(alert: AlertEvent) -> str:
    stable = {k: v for k, v in sorted(alert.labels.items()) if k not in _VOLATILE_LABELS}
    return sha256_of(
        {
            "alertname": alert.alertname,
            "service": alert.service,
            "namespace": alert.namespace,
            "labels": stable,
        }
    )[:32]


def _title_for(alert: AlertEvent) -> str:
    summary = alert.annotations.get("summary")
    if summary:
        return summary[:250]
    return f"{alert.service or 'unknown service'}: {alert.alertname}"


async def record_event(
    session: AsyncSession,
    incident: Incident,
    kind: str,
    actor: str,
    summary: str,
    payload: dict[str, Any] | None = None,
    *,
    publish: bool = True,
) -> IncidentEvent:
    ev = IncidentEvent(
        incident_id=incident.id,
        kind=kind,
        actor=actor,
        summary=summary[:2000],
        payload=redact_obj(payload or {}),
    )
    session.add(ev)
    await session.flush()
    if publish:
        await bus.publish(
            "incident.event",
            {
                "incident": incident.key,
                "event_id": ev.id,
                "kind": kind,
                "actor": actor,
                "summary": ev.summary,
                "payload": ev.payload,
            },
        )
    return ev


async def get_incident(session: AsyncSession, key_or_id: str | uuid.UUID) -> Incident:
    if isinstance(key_or_id, uuid.UUID):
        stmt = select(Incident).where(Incident.id == key_or_id)
    else:
        stmt = select(Incident).where(Incident.key == key_or_id.upper())
    inc = (await session.execute(stmt)).scalar_one_or_none()
    if inc is None:
        raise NotFoundError(f"Incident {key_or_id} not found")
    return inc


async def transition(
    session: AsyncSession, incident: Incident, to: Status | str, *, actor: str, reason: str = ""
) -> Incident:
    current = incident.status
    target = Status(to)
    assert_transition(current, target)
    incident.status = target.value
    now = utcnow()
    if target is Status.RESOLVED:
        incident.resolved_at = now
    if target is Status.REOPENED:
        incident.resolved_at = None
    await record_event(
        session,
        incident,
        "state_changed",
        actor,
        f"{current} → {target.value}" + (f": {reason}" if reason else ""),
        {"from": current, "to": target.value, "reason": reason},
    )
    await append_audit(
        session,
        actor=actor,
        action="incident.transition",
        subject=incident.key,
        payload={"from": current, "to": target.value, "reason": reason},
    )
    await bus.publish("incident.updated", {"incident": incident.key, "status": incident.status})
    return incident


async def acknowledge(
    session: AsyncSession, incident: Incident, user_id: uuid.UUID, username: str
) -> Incident:
    # Acknowledging a closed incident would record a meaningless MTTA; reopen it first.
    if incident.status in TERMINAL_STATES:
        raise ConflictError(f"{incident.key} is {incident.status}; reopen it before acknowledging")
    if incident.acknowledged_at is None:
        incident.acknowledged_at = utcnow()
    incident.owner_id = user_id
    await record_event(session, incident, "acknowledged", username, f"Acknowledged and owned by {username}")
    await append_audit(session, actor=username, action="incident.acknowledge", subject=incident.key)
    await bus.publish("incident.updated", {"incident": incident.key})
    return incident


MAX_AUTO_REINVESTIGATIONS = 2


async def ingest_alert(session: AsyncSession, alert: AlertEvent) -> tuple[Incident | None, bool, bool]:
    """Store an alert and attach it to an incident.

    Returns ``(incident, created, reinvestigate)``. ``reinvestigate`` is true when a new kind of alert joined an
    escalated incident: that is new evidence, so the incident goes back to investigating (at most
    ``MAX_AUTO_REINVESTIGATIONS`` times; after that a human decides). Resolved alerts are stored and attached but never open incidents.
    Deduplication: an open incident with the same fingerprint, or on the same service within the dedup
    window, absorbs the alert (grouping). Severity escalates to the most severe attached alert.
    """
    alert.fingerprint = alert.fingerprint or fingerprint(alert)
    clean_annotations = redact_obj(alert.annotations)
    row = Alert(
        fingerprint=alert.fingerprint,
        source=alert.source,
        alertname=alert.alertname,
        status=alert.status,
        severity=alert.severity,
        service=alert.service,
        namespace=alert.namespace,
        labels=alert.labels,
        annotations=clean_annotations,
        starts_at=alert.starts_at,
        ends_at=alert.ends_at,
    )
    session.add(row)

    # Serialise grouping: Alertmanager sends each alert group as its own concurrent request, and without this
    # lock every request saw "no open incident" and opened its own (found live: one fault in inventory opened
    # three incidents within 13 ms). One lock for all services, because topology grouping crosses services;
    # alert volume is small. Released when the transaction commits.
    await session.execute(select(func.pg_advisory_xact_lock(func.hashtext("aegis:ingest"))))
    since = utcnow() - DEDUP_WINDOW
    open_states = [s.value for s in OPEN_STATES]
    existing = (
        await session.execute(
            select(Incident)
            .where(Incident.status.in_(open_states))
            .where(
                (Incident.fingerprint == alert.fingerprint)
                | ((Incident.service == alert.service) & (Incident.detected_at >= since))
            )
            .order_by(Incident.detected_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    reason = ""
    if existing is not None:
        reason = (
            "same fingerprint" if existing.fingerprint == alert.fingerprint else "same service within window"
        )
        if existing.fingerprint != alert.fingerprint and alert.service:
            # A new kind of signal on a service that already has an older incident, while a service it depends on
            # opened an incident since: the newer upstream fault explains the new symptom better. Live 2026-12-10:
            # an orders pool false alarm (INC-0027, 07:30) absorbed the orders error and latency alerts of an
            # inventory fault opened at 07:59 (INC-0028), and was re-investigated into proposing a restart of orders.
            known = set(
                (
                    await session.execute(select(Alert.alertname).where(Alert.incident_id == existing.id))
                ).scalars()
            )
            if alert.alertname not in known:
                found = await _dependency_incident(session, alert.service, since, open_states)
                if found is not None and found[0].detected_at > existing.detected_at:
                    existing, reason = (
                        found[0],
                        f"{found[1]}; preferred to older {existing.key} on {alert.service}",
                    )
    elif alert.service:
        # A service that depends on one with an open incident is showing a symptom of that incident.
        found = await _dependency_incident(session, alert.service, since, open_states)
        if found is not None:
            existing, reason = found

    if existing is not None:
        row.incident_id = existing.id
        existing.alert_count += 1
        if SEVERITY_ORDER[alert.severity] < SEVERITY_ORDER[existing.severity] and alert.status == "firing":
            await record_event(
                session,
                existing,
                "severity_changed",
                "ingestion",
                f"Severity raised {existing.severity} → {alert.severity} by {alert.alertname}",
                {"from": existing.severity, "to": alert.severity},
            )
            existing.severity = alert.severity
        await record_event(
            session,
            existing,
            "alert_grouped",
            "ingestion",
            f"{alert.alertname} ({alert.status}) grouped: {reason}",
            {"alertname": alert.alertname, "status": alert.status, "fingerprint": alert.fingerprint},
        )
        reinvestigate = False
        if alert.status == "firing" and existing.status == Status.ESCALATED.value:
            await session.flush()  # assigns row.id so the new alert can be excluded below
            seen = set(
                (
                    await session.execute(
                        select(Alert.alertname).where(Alert.incident_id == existing.id, Alert.id != row.id)
                    )
                ).scalars()
            )
            done = (
                await session.execute(
                    select(func.count(IncidentEvent.id)).where(
                        IncidentEvent.incident_id == existing.id, IncidentEvent.kind == "reinvestigation_auto"
                    )
                )
            ).scalar_one()
            if alert.alertname not in seen and done < MAX_AUTO_REINVESTIGATIONS:
                await record_event(
                    session,
                    existing,
                    "reinvestigation_auto",
                    "ingestion",
                    f"New signal {alert.alertname} joined an escalated incident; investigating again",
                    {"alertname": alert.alertname, "attempt": done + 1},
                )
                await transition(
                    session,
                    existing,
                    Status.INVESTIGATING,
                    actor="aegis",
                    reason=f"new alert {alert.alertname}",
                )
                reinvestigate = True
        await session.flush()
        return existing, False, reinvestigate

    if alert.status != "firing":
        await session.flush()
        return None, False, False

    seq = (await session.execute(select(incident_seq.next_value()))).scalar_one()
    incident = Incident(
        key=f"INC-{seq:04d}",
        title=_title_for(alert),
        status=Status.DETECTED.value,
        severity=alert.severity,
        service=alert.service,
        namespace=alert.namespace,
        fingerprint=alert.fingerprint,
        mode=get_settings().data_mode.value,
        labels={k: v for k, v in alert.labels.items() if k not in _VOLATILE_LABELS},
        detected_at=utcnow(),
        alert_count=1,
        scenario_id=alert.labels.get("aegis_scenario"),
    )
    session.add(incident)
    await session.flush()
    row.incident_id = incident.id
    await record_event(
        session,
        incident,
        "detected",
        alert.source,
        f"Detected by {alert.source}: {alert.alertname}",
        {"alertname": alert.alertname, "labels": alert.labels, "annotations": clean_annotations},
    )
    await append_audit(
        session,
        actor=alert.source,
        action="incident.create",
        subject=incident.key,
        payload={"alertname": alert.alertname, "severity": alert.severity, "service": alert.service},
    )
    await bus.publish(
        "incident.created",
        {
            "incident": incident.key,
            "title": incident.title,
            "severity": incident.severity,
            "service": incident.service,
        },
    )
    if incident.service:
        await _link_dependants(session, incident, since, open_states)
    log.info("incident.created", incident=incident.key, service=incident.service, alertname=alert.alertname)
    return incident, True, False


async def _dependency_incident(
    session: AsyncSession, service: str, since: Any, open_states: list[str]
) -> tuple[Incident, str] | None:
    """The open incident (within the window) on the nearest service that ``service`` depends on, per the latest
    topology snapshot."""
    from aegis.topology.service import latest

    snap = await latest(session)
    if snap is None:
        return None
    deps = snap[0].dependencies(service)
    if not deps:
        return None
    candidates = (
        (
            await session.execute(
                select(Incident)
                .where(Incident.status.in_(open_states))
                .where(Incident.service.in_(list(deps)))
                .where(Incident.detected_at >= since)
            )
        )
        .scalars()
        .all()
    )
    if not candidates:
        return None
    best = min(candidates, key=lambda i: (deps[i.service or ""], -i.detected_at.timestamp()))
    hops = deps[best.service or ""]
    return best, f"{service} depends on {best.service} ({hops} hop{'s' if hops > 1 else ''}, topology)"


async def _link_dependants(
    session: AsyncSession, incident: Incident, since: Any, open_states: list[str]
) -> None:
    """A new incident on a service that others depend on: open incidents on those dependants may be its
    symptoms. They are linked, not merged, because their investigations may already be under way."""
    from aegis.topology.service import latest

    snap = await latest(session)
    if snap is None or not incident.service:
        return
    dependants = snap[0].dependants(incident.service)
    if not dependants:
        return
    rows = (
        (
            await session.execute(
                select(Incident)
                .where(Incident.status.in_(open_states))
                .where(Incident.service.in_(list(dependants)))
                .where(Incident.detected_at >= since)
                .where(Incident.id != incident.id)
            )
        )
        .scalars()
        .all()
    )
    for other in rows:
        await record_event(
            session,
            other,
            "linked_incident",
            "ingestion",
            f"{incident.key} opened on {incident.service}, which {other.service} depends on: this may be a symptom",
            {"incident": incident.key, "relation": "possible_cause"},
        )
        await record_event(
            session,
            incident,
            "linked_incident",
            "ingestion",
            f"{other.key} on {other.service} depends on {incident.service}: possibly a symptom of this incident",
            {"incident": other.key, "relation": "possible_symptom"},
        )


async def count_open(session: AsyncSession) -> int:
    return int(
        (
            await session.execute(
                select(func.count())
                .select_from(Incident)
                .where(Incident.status.in_([s.value for s in OPEN_STATES]))
            )
        ).scalar_one()
    )
