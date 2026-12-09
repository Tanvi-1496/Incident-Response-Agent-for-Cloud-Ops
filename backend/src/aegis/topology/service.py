"""Discover the service topology from traces and keep dated snapshots.

Source: Jaeger's dependencies API (``/api/dependencies``), which derives ``caller → callee`` edges from spans, so it
reflects real traffic rather than configuration. The latest snapshot is read from the database on hot paths
(alert ingestion), never fetched there: ingestion must not depend on Jaeger being up.
"""

from __future__ import annotations

import time
from datetime import timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aegis.core.clock import utcnow
from aegis.core.config import get_settings
from aegis.core.logging import get_logger
from aegis.db.models import TopologySnapshot
from aegis.topology.graph import Topology

log = get_logger(__name__)

LOOKBACK = timedelta(hours=1)
STALE_AFTER = timedelta(hours=6)  # older snapshots are not used for grouping
_transport: httpx.AsyncBaseTransport | None = None


def set_transport(t: httpx.AsyncBaseTransport | None) -> None:
    """Tests: route Jaeger calls to a mock transport."""
    global _transport
    _transport = t


async def fetch_from_jaeger(lookback: timedelta = LOOKBACK) -> Topology:
    s = get_settings()
    params = {"endTs": int(time.time() * 1000), "lookback": int(lookback.total_seconds() * 1000)}
    async with httpx.AsyncClient(timeout=5.0, transport=_transport) as c:
        r = await c.get(f"{s.jaeger_url.rstrip('/')}/api/dependencies", params=params)
        r.raise_for_status()
        data = r.json().get("data") or []
    if not isinstance(data, list):
        raise ValueError("unexpected Jaeger dependencies payload")
    return Topology.from_pairs([d for d in data if isinstance(d, dict)])


async def refresh(session: AsyncSession) -> TopologySnapshot | None:
    """Fetch and store a snapshot. Returns None (and logs) when Jaeger is unavailable or has no edges."""
    try:
        topo = await fetch_from_jaeger()
    except (httpx.HTTPError, ValueError) as e:
        log.warning("topology.refresh_failed", error=type(e).__name__)
        return None
    if not topo.edges:
        log.info("topology.empty")
        return None
    snap = TopologySnapshot(source="jaeger", graph=topo.to_dict())
    session.add(snap)
    await session.flush()
    log.info("topology.refreshed", services=len(topo.services()), edges=len(topo.edges))
    return snap


async def latest(
    session: AsyncSession, max_age: timedelta = STALE_AFTER
) -> tuple[Topology, TopologySnapshot] | None:
    snap = (
        await session.execute(
            select(TopologySnapshot)
            .where(TopologySnapshot.ts >= utcnow() - max_age)
            .order_by(TopologySnapshot.ts.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return (Topology.from_dict(snap.graph), snap) if snap else None
