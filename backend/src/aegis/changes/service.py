"""Record and read the change log.

Sources, each labelled in ``Change.source``:

* ``prometheus:build_info``: the Sentinel sees a new ``meridian_build_info`` version series for a service and
  records a deployment at that series' first sample (telemetry, so no CI integration is needed);
* ``aegis-warden``: every remediation AEGIS executes (kind ``remediation``, never treated as a code change);
* a CI/CD system or a person through ``POST /changes`` (HMAC/bearer webhook or an authenticated responder).

Records are deduplicated on ``dedup_key``; details are redacted and never hold secret values.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from aegis.db.models import Change
from aegis.security.redaction import redact, redact_obj

KINDS = ("deployment", "config", "scale", "image", "remediation")
VERSIONS_KEY = "aegis:changes:versions:{service}"


async def record_change(
    session: AsyncSession,
    *,
    ts: datetime,
    kind: str,
    target: str,
    summary: str,
    source: str,
    dedup_key: str,
    namespace: str = "meridian",
    revision: str | None = None,
    details: dict[str, Any] | None = None,
) -> bool:
    """Insert one change; False when ``dedup_key`` was already recorded."""
    if kind not in KINDS:
        raise ValueError(f"unknown change kind {kind!r}")
    stmt = (
        insert(Change)
        .values(
            ts=ts,
            kind=kind,
            namespace=namespace,
            target=target,
            revision=revision,
            summary=redact(summary)[:1000],
            details=redact_obj(details or {}),
            source=source,
            dedup_key=dedup_key[:128],
        )
        .on_conflict_do_nothing(index_elements=["dedup_key"])
        .returning(Change.id)
    )
    return (await session.execute(stmt)).scalar_one_or_none() is not None


async def list_changes(
    session: AsyncSession,
    since: datetime,
    *,
    service: str | None = None,
    kind: str | None = None,
    limit: int = 200,
) -> list[Change]:
    q = select(Change).where(Change.ts >= since).order_by(Change.ts.desc()).limit(limit)
    if service:
        q = q.where(Change.target == service)
    if kind:
        q = q.where(Change.kind == kind)
    return list((await session.execute(q)).scalars())


def new_versions(series: list[dict[str, Any]], seen: set[str]) -> list[tuple[str, float]]:
    """(version, first sample) for build_info series not seen before. Pure.

    With nothing seen yet, the oldest version in the window is the baseline and only later ones are new:
    a service's first observation is not a deployment.
    """
    firsts: dict[str, float] = {}
    for s in series:
        v = str(s.get("labels", {}).get("version") or "")
        pts = [p for p in s.get("points", []) if p and p[1] == p[1]]
        if v and pts:
            firsts[v] = min(firsts.get(v, pts[0][0]), pts[0][0])
    ordered = sorted(firsts.items(), key=lambda x: x[1])
    if not seen:
        return ordered[1:]
    return [(v, t) for v, t in ordered if v not in seen]


async def scan_versions(
    redis: Any, session: AsyncSession, service: str, namespace: str | None, series: list[dict[str, Any]]
) -> list[str]:
    """Record deployments for new build_info versions of ``service``; returns the versions recorded."""
    from datetime import UTC

    key = VERSIONS_KEY.format(service=service)
    seen = {v.decode() if isinstance(v, bytes) else str(v) for v in await redis.smembers(key)}
    fresh = new_versions(series, seen)
    firsts = sorted(
        (
            (str(x["labels"]["version"]), x["points"][0][0])
            for x in series
            if x.get("labels", {}).get("version") and x.get("points")
        ),
        key=lambda vt: vt[1],
    )
    all_versions = {v for v, _ in firsts}
    previous = sorted(seen) if seen else [v for v, _ in firsts[:1]]  # the baseline version
    recorded = []
    for version, first in fresh:
        at = datetime.fromtimestamp(first, UTC)
        if await record_change(
            session,
            ts=at,
            kind="deployment",
            target=service,
            namespace=namespace or "meridian",
            revision=version[:64],
            summary=f"{service} now runs version {version} (was {', '.join(previous) or 'unknown'})",
            details={"from": previous, "to": version, "detected_from": "meridian_build_info"},
            source="prometheus:build_info",
            dedup_key=f"build_info:{service}:{version}",
        ):
            recorded.append(version)
    if all_versions:
        await redis.sadd(key, *all_versions)
    return recorded


def as_dict(c: Change) -> dict[str, Any]:
    return {
        "ts": c.ts.isoformat(),
        "kind": c.kind,
        "namespace": c.namespace,
        "target": c.target,
        "revision": c.revision,
        "summary": c.summary,
        "details": json.loads(json.dumps(c.details, default=str)),
        "source": c.source,
    }
