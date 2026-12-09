"""Disturbed windows: stretches of a service's telemetry that must not be used as its baseline.

A baseline is "what normal looked like". Taking "the last N points before X" breaks as soon as incidents
come close together (repeated demo runs, flapping faults): the earlier fault, and the restart or rollback
that fixed it, land inside the next baseline. Measured live: a restart empties the Meridian connection pool,
which then takes about ten minutes to refill to its steady 4 of 5 under load; a Sentinel baseline that included
that refill expected 43 % and called the normal 80 % an anomaly (a false positive the Tribunal then refuted).

The windows come from stored incidents, never from the telemetry itself: from ``LEAD`` before an incident's
first alert (the fault starts before anything fires) to ``SETTLE`` after it ended (the remediation and its
recovery). Incidents on services this one depends on count too, since their faults reach it.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

LEAD = timedelta(minutes=10)
SETTLE = timedelta(minutes=15)  # a pool refill after a restart took ~10 min live; keep a margin

Window = tuple[float, float]


def undisturbed(points: Sequence[Sequence[float]], windows: Sequence[Window]) -> list[list[float]]:
    """The points outside every window. Pure."""
    return [[t, v] for t, v in points if not any(a <= t < b for a, b in windows)]


def merge(windows: Iterable[Window]) -> list[Window]:
    out: list[list[float]] = []
    for a, b in sorted(windows):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


async def affecting_services(session: AsyncSession, service: str) -> list[str]:
    """The service itself plus the services it depends on, from the latest topology snapshot."""
    from aegis.topology.service import latest

    found = await latest(session)
    deps = list(found[0].dependencies(service)) if found is not None else []
    return [service, *deps]


async def disturbed_windows(
    session: AsyncSession,
    service: str,
    since: datetime,
    until: datetime,
    *,
    exclude_incident: Any = None,
) -> list[Window]:
    """Merged [start, end) windows (epoch seconds) when incidents disturbed ``service`` between since and until."""
    from aegis.db.models import Alert, Incident

    services = await affecting_services(session, service)
    first_alert = (
        select(Alert.incident_id, func.min(Alert.starts_at).label("first"))
        .group_by(Alert.incident_id)
        .subquery()
    )
    q = (
        select(
            Incident.id,
            Incident.detected_at,
            Incident.resolved_at,
            Incident.updated_at,
            Incident.status,
            first_alert.c.first,
        )
        .outerjoin(first_alert, first_alert.c.incident_id == Incident.id)
        .where(
            Incident.service.in_(services),
            Incident.detected_at <= until + LEAD,
            or_(
                Incident.resolved_at >= since - SETTLE,
                and_(Incident.resolved_at.is_(None), Incident.status != "suppressed"),
                and_(Incident.status == "suppressed", Incident.updated_at >= since - SETTLE),
            ),
        )
    )
    if exclude_incident is not None:
        q = q.where(Incident.id != exclude_incident)
    windows: list[Window] = []
    for _id, detected, resolved, updated, status, first in (await session.execute(q)).all():
        start = min(x for x in (first, detected) if x is not None) - LEAD
        if resolved is not None:
            end = resolved
        elif status == "suppressed":  # terminal without a resolution time
            end = updated
        else:  # still open: disturbed up to now
            end = until
        windows.append((start.timestamp(), (end + SETTLE).timestamp()))
    return merge(windows)
