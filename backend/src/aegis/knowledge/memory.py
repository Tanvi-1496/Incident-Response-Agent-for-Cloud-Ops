"""Validated SRE memory.

Only incidents whose root cause a human confirmed are remembered, so the agents never learn from their own
unverified guesses. Postgres holds the memory (the source of truth); the vector store holds an index of it that
is rebuilt from Postgres whenever the two disagree.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy import select

from aegis.core.logging import get_logger
from aegis.db.models import ActionProposal, Alert, Hypothesis, Incident, MemoryItem, OperatorFeedback
from aegis.db.session import session_scope
from aegis.knowledge.embeddings import get_embedder
from aegis.knowledge.store import get_store

log = get_logger(__name__)
SUCCEEDED = {"succeeded", "verified"}
MIN_SIMILARITY = 0.35


def _slug(s: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in s.lower())


def collection_name() -> str:
    return f"aegis_memory__{_slug(get_embedder().name)}"


def fingerprint_text(
    service: str | None, fault_class: str, alerts: list[str], title: str, statement: str
) -> str:
    return (
        f"service {service or 'unknown'}; fault {fault_class.replace('_', ' ')}; "
        f"alerts {', '.join(sorted(set(alerts))) or 'none'}. {title}. {statement}"
    )


@dataclass
class Recollection:
    incident: str
    service: str | None
    fault_class: str
    root_cause: str
    resolution: str
    action_type: str | None
    action_succeeded: bool | None
    similarity: float

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


async def memorise_incident(key: str, user_id: str | None) -> MemoryItem | None:
    """Remember a confirmed root cause. Idempotent per incident; refuses without a confirmation."""
    async with session_scope() as db:
        inc = (await db.execute(select(Incident).where(Incident.key == key))).scalar_one_or_none()
        if inc is None:
            log.warning("memory.unknown_incident", incident=key)
            return None
        fb = (
            await db.execute(
                select(OperatorFeedback)
                .where(
                    OperatorFeedback.incident_id == inc.id, OperatorFeedback.verdict == "confirm_root_cause"
                )
                .order_by(OperatorFeedback.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if fb is None:
            log.warning("memory.unconfirmed", incident=key)
            return None
        hyp_id = (
            fb.target_id if fb.target_type == "hypothesis" and fb.target_id else inc.root_cause_hypothesis_id
        )
        hyp = await db.get(Hypothesis, hyp_id) if hyp_id else None
        if hyp is None or hyp.incident_id != inc.id:
            log.warning("memory.no_hypothesis", incident=key)
            return None
        alerts = list(
            (await db.execute(select(Alert.alertname).where(Alert.incident_id == inc.id))).scalars()
        )
        actions = list(
            (
                await db.execute(
                    select(ActionProposal)
                    .where(
                        ActionProposal.incident_id == inc.id,
                        ActionProposal.status.in_(SUCCEEDED | {"failed", "rolled_back"}),
                    )
                    .order_by(ActionProposal.updated_at.desc())
                )
            ).scalars()
        )
        act = actions[0] if actions else None
        resolution = (
            f"{act.action_type} on {act.target.get('name', act.target)}: {act.status}"
            if act
            else (inc.summary or "No remediation recorded in AEGIS.")
        )
        text = fingerprint_text(
            hyp.component or inc.service, hyp.fault_class, alerts, hyp.title, hyp.statement
        )
        item = (
            await db.execute(select(MemoryItem).where(MemoryItem.incident_id == inc.id))
        ).scalar_one_or_none()
        if item is None:
            item = MemoryItem(incident_id=inc.id, confirmed_by=uuid.UUID(user_id) if user_id else fb.user_id)
            db.add(item)
        item.fingerprint_text = text
        item.fault_class = hyp.fault_class
        item.service = hyp.component or inc.service
        item.root_cause = f"{hyp.title}. {hyp.statement}"
        item.resolution = resolution
        item.action_type = act.action_type if act else None
        item.action_succeeded = (act.status in SUCCEEDED) if act else None
        await db.flush()
        mid = str(item.id)
    store = await get_store()
    emb = get_embedder()
    await store.ensure(collection_name(), emb.dim)
    await store.upsert(
        collection_name(), [(mid, emb.embed([text])[0], {"incident": key, "fault_class": hyp.fault_class})]
    )
    log.info("memory.memorised", incident=key, fault_class=item.fault_class)
    return item


async def _sync(rows: list[tuple[MemoryItem, str]]) -> None:
    store = await get_store()
    emb = get_embedder()
    coll = collection_name()
    await store.ensure(coll, emb.dim)
    if await store.count(coll) != len(rows):
        await store.drop(coll)
        await store.ensure(coll, emb.dim)
        if rows:
            vecs = emb.embed([m.fingerprint_text for m, _ in rows])
            await store.upsert(
                coll,
                [
                    (str(m.id), v, {"incident": k, "fault_class": m.fault_class})
                    for (m, k), v in zip(rows, vecs, strict=True)
                ],
            )


async def recall(text: str, k: int = 3, exclude: str | None = None) -> list[Recollection]:
    """Past confirmed incidents most similar to ``text`` (similarity ≥ MIN_SIMILARITY)."""
    async with session_scope() as db:
        rows = [
            (m, key)
            for m, key in (
                await db.execute(
                    select(MemoryItem, Incident.key).join(Incident, Incident.id == MemoryItem.incident_id)
                )
            ).tuples()
        ]
    if not rows:
        return []
    await _sync(rows)
    by_id = {str(m.id): (m, key) for m, key in rows}
    hits = await (await get_store()).search(collection_name(), get_embedder().embed_query(text), k + 1)
    out = []
    for h in hits:
        m, key = by_id.get(h.key, (None, ""))
        if m is None or key == exclude or h.score < MIN_SIMILARITY:
            continue
        out.append(
            Recollection(
                key,
                m.service,
                m.fault_class,
                m.root_cause,
                m.resolution,
                m.action_type,
                m.action_succeeded,
                round(h.score, 4),
            )
        )
    return out[:k]
