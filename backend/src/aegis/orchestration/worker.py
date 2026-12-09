"""Job worker: consumes ``aegis:jobs`` (Redis Streams consumer group) and runs investigations.

* At-least-once delivery: a job is acknowledged after it is handled; jobs left pending by a crashed worker are
  reclaimed after ``CLAIM_IDLE_MS``.
* One investigation per incident at a time (Redis lock with TTL).
* Every run is bounded by ``investigation_timeout_s``; a timeout or crash moves the incident to ``failed`` with
  the reason on its timeline, never silently.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import signal
import socket
import uuid
from typing import Any

from langchain_core.runnables import RunnableConfig
from sqlalchemy import select

from aegis.core.config import get_settings
from aegis.core.logging import configure_logging, get_logger
from aegis.db.models import Incident
from aegis.db.session import dispose_engine, session_scope
from aegis.events.bus import JOBS_GROUP, JOBS_STREAM, close_redis, ensure_job_group, get_redis
from aegis.incidents import service
from aegis.incidents.lifecycle import Status, can_transition
from aegis.orchestration.graph import build_graph

log = get_logger(__name__)
CLAIM_IDLE_MS = 15 * 60 * 1000
LOCK_PREFIX = "aegis:lock:incident:"


def _pg_dsn(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


class Investigator:
    """Owns the compiled graph and its checkpointer."""

    def __init__(self, checkpointer: Any | None = None) -> None:
        self.graph = build_graph().compile(checkpointer=checkpointer)

    async def investigate(self, incident_key: str, rerun: bool = False) -> dict[str, Any]:
        thread = f"{incident_key}:{uuid.uuid4().hex[:8]}"
        cfg: RunnableConfig = {"configurable": {"thread_id": thread}, "recursion_limit": 50}
        result: dict[str, Any] = await self.graph.ainvoke({"incident_key": incident_key, "rerun": rerun}, cfg)
        result["thread_id"] = thread
        return result


async def _fail(incident_key: str, reason: str) -> None:
    async with session_scope() as db:
        inc = (await db.execute(select(Incident).where(Incident.key == incident_key))).scalar_one_or_none()
        if inc is None:
            return
        if can_transition(inc.status, Status.FAILED.value):
            await service.transition(db, inc, Status.FAILED, actor="aegis", reason=reason)
        else:
            await service.record_event(db, inc, "investigation_failed", "aegis", reason)


async def handle_job(inv: Investigator, kind: str, payload: dict[str, Any]) -> None:
    s = get_settings()
    if kind == "investigate":
        key = str(payload["incident"])
        r = get_redis()
        lock = f"{LOCK_PREFIX}{key}"
        if not await r.set(lock, os.getpid(), nx=True, ex=s.investigation_timeout_s + 60):
            log.info("worker.investigation_already_running", incident=key)
            return
        try:
            result = await asyncio.wait_for(
                inv.investigate(key, bool(payload.get("rerun"))), timeout=s.investigation_timeout_s
            )
            log.info(
                "worker.investigation_done",
                incident=key,
                outcome=result.get("conclusion", {}).get("outcome"),
                thread=result["thread_id"],
            )
        except TimeoutError:
            await _fail(key, f"investigation exceeded {s.investigation_timeout_s}s")
        except Exception as e:
            log.exception("worker.investigation_crashed", incident=key)
            await _fail(key, f"investigation error: {type(e).__name__}: {str(e)[:300]}")
        finally:
            await r.delete(lock)
        return
    if kind == "memorise":
        from aegis.knowledge.memory import memorise_incident  # Phase 7

        await memorise_incident(str(payload["incident"]), payload.get("user_id"))
        return
    log.warning("worker.unknown_job", kind=kind)


async def run_worker() -> None:
    configure_logging()
    s = get_settings()
    consumer = f"{socket.gethostname()}-{os.getpid()}"
    await ensure_job_group()
    r = get_redis()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):  # not available on Windows event loops
            loop.add_signal_handler(sig, stop.set)

    async def serve(inv: Investigator) -> None:
        log.info("worker.started", consumer=consumer)
        claimed = await r.xautoclaim(JOBS_STREAM, JOBS_GROUP, consumer, CLAIM_IDLE_MS, "0-0", count=50)
        backlog: list[Any] = list(claimed[1]) if claimed else []
        while not stop.is_set():
            if backlog:
                entries, backlog = backlog, []
            else:
                resp: Any = await r.xreadgroup(JOBS_GROUP, consumer, {JOBS_STREAM: ">"}, count=4, block=5000)
                entries = [e for _, msgs in (resp or []) for e in msgs]
            for msg_id, fields in entries:
                try:
                    await handle_job(inv, fields.get("kind", ""), json.loads(fields.get("payload", "{}")))
                except Exception:
                    log.exception("worker.job_failed", id=msg_id)
                finally:
                    await r.xack(JOBS_STREAM, JOBS_GROUP, msg_id)

    try:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

        async with AsyncPostgresSaver.from_conn_string(_pg_dsn(s.database_url)) as saver:
            await saver.setup()
            await serve(Investigator(saver))
    finally:
        await close_redis()
        await dispose_engine()
