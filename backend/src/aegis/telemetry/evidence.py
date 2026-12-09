"""Evidence Ledger: run a catalogue query, summarise it, store it with a digest, replay it later."""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select

from aegis.core.clock import utcnow
from aegis.core.config import get_settings
from aegis.core.hashing import sha256_of
from aegis.core.logging import get_logger
from aegis.db.models import Change, EvidenceItem, ToolCall, evidence_seq
from aegis.db.session import session_scope
from aegis.events.bus import publish
from aegis.security.redaction import redact_obj
from aegis.telemetry.backends import TelemetryBackend, TelemetryUnavailable, get_backend
from aegis.telemetry.catalogue import TemplateError, get_template
from aegis.telemetry.summarise import summarise

log = get_logger(__name__)


@dataclass
class Evidence:
    key: str
    template: str
    kind: str
    source: str
    query: str
    params: dict[str, str]
    window_start: datetime
    window_end: datetime
    summary: str
    stats: dict[str, Any]
    digest: str

    @property
    def verdict(self) -> str:
        return str(self.stats.get("verdict", "no_data"))

    def brief(self) -> dict[str, Any]:
        """Compact form for prompts and agent state."""
        s = {k: v for k, v in self.stats.items() if k not in ("series", "templates", "changes")}
        if "templates" in self.stats:
            s["templates"] = [
                {k: t[k] for k in ("template", "count", "first_seen")} for t in self.stats["templates"][:3]
            ]
        if "series" in self.stats:
            s["series"] = [
                {
                    k: v
                    for k, v in x.items()
                    if k
                    in (
                        "label",
                        "baseline_mean",
                        "current_mean",
                        "current_max",
                        "verdict",
                        "onset",
                        "p_value",
                    )
                }
                for x in self.stats["series"][:4]
            ]
        if "changes" in self.stats:
            s["changes"] = self.stats["changes"][-3:]
        return {"key": self.key, "template": self.template, "summary": self.summary, "stats": s}


async def _changes(params: dict[str, str], start: datetime, end: datetime) -> dict[str, Any]:
    async with session_scope() as db:
        rows = (
            (
                await db.execute(
                    select(Change)
                    .where(Change.target == params["service"], Change.ts >= start, Change.ts <= end)
                    .order_by(Change.ts)
                )
            )
            .scalars()
            .all()
        )
    return {
        "type": "changes",
        "changes": [
            {
                "ts": c.ts.isoformat(),
                "kind": c.kind,
                "revision": c.revision,
                "summary": c.summary,
                "source": c.source,
            }
            for c in rows
        ],
    }


class EvidenceCollector:
    def __init__(
        self,
        incident_id: uuid.UUID,
        captured_by: str,
        agent_run_id: uuid.UUID | None = None,
        backend: TelemetryBackend | None = None,
    ) -> None:
        self.incident_id = incident_id
        self.captured_by = captured_by
        self.agent_run_id = agent_run_id
        self.backend = backend or get_backend()
        self.s = get_settings()

    async def _fetch(
        self, template: str, query: str, params: dict[str, str], start: datetime, end: datetime, step_s: int
    ) -> dict[str, Any]:
        t = get_template(template)
        if t.source == "aegis":
            return await _changes(params, start, end)
        return await asyncio.wait_for(
            self.backend.fetch(t, query, params, start, end, step_s), timeout=self.s.telemetry_timeout_s + 2
        )

    async def collect(
        self,
        template: str,
        params: dict[str, str],
        start: datetime,
        end: datetime,
        anchor: datetime,
        step_s: int = 15,
    ) -> Evidence | None:
        """Run one catalogue query. Returns None (and records why) when the backend cannot answer."""
        t = get_template(template)
        query = t.render(params)  # raises TemplateError before anything runs
        t0 = time.perf_counter()
        error: str | None = None
        result: dict[str, Any] = {}
        try:
            result = redact_obj(await self._fetch(template, query, params, start, end, step_s))
        except (TelemetryUnavailable, TimeoutError) as e:
            error = str(e) or type(e).__name__
        ms = int((time.perf_counter() - t0) * 1000)
        ev: Evidence | None = None
        async with session_scope() as db:
            if error is None:
                summary, stats = summarise(t, params, result, anchor)
                seq = (await db.execute(select(evidence_seq.next_value()))).scalar_one()
                digest = sha256_of(result)
                item = EvidenceItem(
                    key=f"EV-{seq:06d}",
                    incident_id=self.incident_id,
                    kind=t.kind,
                    source=t.source,
                    template=t.name,
                    query=query,
                    params={**params, "step_s": step_s, "anchor": anchor.isoformat()},
                    window_start=start,
                    window_end=end,
                    result=result | {"stats": stats},
                    result_digest=digest,
                    summary=summary,
                    captured_by=self.captured_by,
                )
                db.add(item)
                ev = Evidence(
                    item.key, t.name, t.kind, t.source, query, params, start, end, summary, stats, digest
                )
            if self.agent_run_id is not None:
                db.add(
                    ToolCall(
                        agent_run_id=self.agent_run_id,
                        incident_id=self.incident_id,
                        tool=f"query:{template}",
                        args=params,
                        status="ok" if error is None else "error",
                        duration_ms=ms,
                        evidence_key=ev.key if ev else None,
                        error=error,
                    )
                )
        if ev is not None:
            try:
                await publish(
                    "evidence.captured",
                    {
                        "incident_id": str(self.incident_id),
                        "key": ev.key,
                        "template": ev.template,
                        "summary": ev.summary,
                        "verdict": ev.verdict,
                        "agent": self.captured_by,
                    },
                )
            except Exception:
                log.warning("evidence.publish_failed", key=ev.key)
        else:
            log.warning("evidence.unavailable", template=template, error=error)
        return ev


@dataclass
class ReplayResult:
    key: str
    original_digest: str
    replay_digest: str
    match: bool
    summary_then: str
    summary_now: str
    replayed_at: datetime


async def replay_evidence(key: str, backend: TelemetryBackend | None = None) -> ReplayResult:
    """Re-run a stored query over its stored window and compare digests."""
    async with session_scope() as db:
        item = (await db.execute(select(EvidenceItem).where(EvidenceItem.key == key))).scalar_one_or_none()
        if item is None:
            raise KeyError(key)
        if not item.template or ":" in item.template:
            raise TemplateError(
                "derived evidence is replayed through the evidence it cites"
                if item.kind == "test"
                else "knowledge evidence is pinned to the corpus digest stored with it, not re-queried"
            )
        params = {k: v for k, v in item.params.items() if k not in ("step_s", "anchor")}
        step = int(item.params.get("step_s", 15))
        anchor = datetime.fromisoformat(item.params["anchor"])
        start, end = item.window_start, item.window_end
        stored_digest, then = item.result_digest, item.summary
    assert start is not None and end is not None
    collector = EvidenceCollector(uuid.uuid4(), "replay", backend=backend)
    t = get_template(item.template)
    result = redact_obj(await collector._fetch(t.name, t.render(params), params, start, end, step))
    digest = sha256_of(result)
    now_summary, _ = summarise(t, params, result, anchor)
    now = utcnow()
    async with session_scope() as db:
        it = (await db.execute(select(EvidenceItem).where(EvidenceItem.key == key))).scalar_one()
        it.replay_count += 1
        it.last_replay_digest = digest
        it.last_replayed_at = now
    return ReplayResult(key, stored_digest, digest, digest == stored_digest, then, now_summary, now)


async def record_derived(
    incident_id: uuid.UUID,
    captured_by: str,
    name: str,
    description: str,
    params: dict[str, Any],
    result: dict[str, Any],
    summary: str,
    cites: list[str],
    kind: str = "test",
) -> str:
    """Store evidence computed from other evidence (a falsification-test verdict, for instance).

    Derived evidence is not re-executed directly: replaying it means replaying the evidence it cites, which is
    recorded in ``result["cites"]``.
    """
    body = redact_obj({**result, "cites": cites})
    async with session_scope() as db:
        seq = (await db.execute(select(evidence_seq.next_value()))).scalar_one()
        key = f"EV-{seq:06d}"
        db.add(
            EvidenceItem(
                key=key,
                incident_id=incident_id,
                kind=kind,
                source="aegis",
                template=f"{'kb' if kind == 'knowledge' else kind}:{name}",
                query=description,
                params=params,
                result=body,
                result_digest=sha256_of(body),
                summary=summary[:2000],
                captured_by=captured_by,
            )
        )
    return key
