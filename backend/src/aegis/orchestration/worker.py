"""Job worker: consumes ``aegis:jobs`` (Redis Streams consumer group) and runs investigations.

* At-least-once delivery: a job is acknowledged after it is handled. A live worker touches the jobs it is
  running every ``TOUCH_S`` (XCLAIM resets their idle time), so any job idle for ``CLAIM_IDLE_MS`` belongs to a
  worker that died or was replaced; every worker reclaims such jobs every ``RECLAIM_S``, not only at start-up
  (observed live: a job delivered two minutes before a worker restart stayed pending for good).
* One investigation per incident at a time: a Redis lock that names the worker holding it. Every worker keeps a
  short-lived liveness key; a lock whose holder is no longer alive is taken over, never obeyed (observed live
  2026-12-10: a worker replaced mid-investigation left its lock behind, the reclaimed job saw "already running"
  and was dropped, and INC-0029 stayed "investigating" with nobody working on it).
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
from datetime import timedelta
from typing import Any

from langchain_core.runnables import RunnableConfig
from redis.exceptions import RedisError
from sqlalchemy import func, select

from aegis.core.clock import utcnow
from aegis.core.config import get_settings
from aegis.core.heartbeat import beat
from aegis.core.logging import configure_logging, get_logger
from aegis.db.models import Alert, Incident
from aegis.db.session import dispose_engine, session_scope
from aegis.events.bus import JOBS_GROUP, JOBS_STREAM, close_redis, enqueue_job, ensure_job_group, get_redis
from aegis.incidents import service
from aegis.incidents.lifecycle import Status, can_transition
from aegis.orchestration.graph import build_graph

log = get_logger(__name__)
CLAIM_IDLE_MS = 3 * 60 * 1000
TOUCH_S = 30.0
RECLAIM_S = 60.0
# A job whose worker died this many times (crash, OOM kill) is not handed out again: retrying it would only kill
# the next worker too (live 2026-12-10: an investigation OOM-killed the worker on every reclaim).
MAX_DELIVERIES = 3
ALIVE_PREFIX = "aegis:worker:alive:"
ALIVE_TTL_S = 3 * int(TOUCH_S)  # three missed touches: the worker is gone
# This process's identity in locks: set by run_worker to the consumer name; unique per process otherwise.
OWNER = f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:8]}"

# Take over ``KEYS[1]`` only if it still holds ``ARGV[1]`` (the dead holder), so two workers cannot both win.
_TAKE_OVER = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('set', KEYS[1], ARGV[2], 'EX', ARGV[3]) else return false end"
_RELEASE = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"


async def mark_alive(owner: str | None = None) -> None:
    await get_redis().set(f"{ALIVE_PREFIX}{owner or OWNER}", "1", ex=ALIVE_TTL_S)


async def acquire_incident_lock(key: str, ttl_s: int) -> bool:
    """True when this worker may investigate ``key``: the lock was free, or its holder is no longer alive."""
    r = get_redis()
    lock = f"{LOCK_PREFIX}{key}"
    await mark_alive()
    if await r.set(lock, OWNER, nx=True, ex=ttl_s):
        return True
    holder = await r.get(lock)
    if holder is None:  # released between the two calls
        return bool(await r.set(lock, OWNER, nx=True, ex=ttl_s))
    holder = holder.decode() if isinstance(holder, bytes) else str(holder)
    if holder == OWNER or await r.exists(f"{ALIVE_PREFIX}{holder}"):
        return False
    if await r.eval(_TAKE_OVER, 1, lock, holder, OWNER, ttl_s):  # type: ignore[misc]
        log.warning("worker.lock_taken_over", incident=key, dead_holder=holder)
        return True
    return False


async def release_incident_lock(key: str) -> None:
    await get_redis().eval(_RELEASE, 1, f"{LOCK_PREFIX}{key}", OWNER)  # type: ignore[misc]


LOCK_PREFIX = "aegis:lock:incident:"


def _pg_dsn(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


class Investigator:
    """Owns the compiled graphs (investigation and remediation) and their checkpointer."""

    def __init__(self, checkpointer: Any | None = None) -> None:
        from langgraph.checkpoint.memory import InMemorySaver

        from aegis.remediation.graph import build_remediation_graph

        self.graph = build_graph().compile(checkpointer=checkpointer)
        # Remediation suspends for human approval, so it always needs a checkpointer; in-memory only in tests.
        self.remediation = build_remediation_graph().compile(checkpointer=checkpointer or InMemorySaver())

    async def remediate(self, incident_key: str) -> dict[str, Any]:
        thread = f"rem:{incident_key}:{uuid.uuid4().hex[:8]}"
        cfg: RunnableConfig = {"configurable": {"thread_id": thread}, "recursion_limit": 30}
        result: dict[str, Any] = await self.remediation.ainvoke(
            {"incident_key": incident_key, "thread_id": thread}, cfg
        )
        result["thread_id"] = thread
        return result

    async def resume(self, thread: str, decision: dict[str, Any]) -> dict[str, Any]:
        from langgraph.types import Command

        cfg: RunnableConfig = {"configurable": {"thread_id": thread}, "recursion_limit": 30}
        snap = await self.remediation.aget_state(cfg)
        if "await_approval" not in (snap.next or ()):
            # Redelivered job, or the plan was superseded: never act on a decision twice.
            log.warning("worker.no_pending_approval", thread=thread)
            return {"skipped": True}
        result: dict[str, Any] = await self.remediation.ainvoke(Command(resume=decision), cfg)
        return result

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


async def drop_poison_jobs(r: Any, entries: list[Any]) -> list[Any]:
    """Return the reclaimed entries that may run again; give up on those delivered more than MAX_DELIVERIES
    times. A dropped job is acknowledged, and its incident is marked failed with the reason, never left
    "investigating" with nobody working on it."""
    keep: list[Any] = []
    for msg_id, fields in entries:
        try:
            info = await r.xpending_range(JOBS_STREAM, JOBS_GROUP, min=msg_id, max=msg_id, count=1)
            times = int(info[0]["times_delivered"]) if info else 1
        except (RedisError, OSError, KeyError, IndexError):
            times = 1
        if times <= MAX_DELIVERIES:
            keep.append((msg_id, fields))
            continue
        kind = fields.get("kind", "")
        log.error("worker.job_abandoned", id=msg_id, kind=kind, deliveries=times)
        with contextlib.suppress(RedisError, OSError):
            await r.xack(JOBS_STREAM, JOBS_GROUP, msg_id)
        try:
            incident = json.loads(fields.get("payload", "{}")).get("incident")
        except ValueError:
            incident = None
        if incident:
            await _fail(
                str(incident),
                f"{kind} job abandoned: the worker running it stopped {times - 1} times "
                "(crash or out of memory); see the worker logs",
            )
    return keep


async def _settle(incident_key: str) -> None:
    """Let the evidence window mature before investigating.

    Detection can be fast (the Sentinel alarms within a minute of onset); an investigation started then sees a
    handful of post-onset points, too few for its significance tests (observed live: p95 latency 6 ms → 1.1 s
    judged "normal" on four points). Wait until the first alert is ``investigation_settle_s`` old."""
    s = get_settings()
    async with session_scope() as db:
        first = (
            await db.execute(
                select(func.min(Alert.starts_at))
                .join(Incident, Incident.id == Alert.incident_id)
                .where(Incident.key == incident_key)
            )
        ).scalar()
    if first is None:
        return
    wait = (first + timedelta(seconds=s.investigation_settle_s) - utcnow()).total_seconds()
    if wait > 0:
        log.info("worker.settling", incident=incident_key, wait_s=round(wait))
        await asyncio.sleep(min(wait, s.investigation_settle_s))


async def handle_job(inv: Investigator, kind: str, payload: dict[str, Any]) -> None:
    s = get_settings()
    if kind == "investigate":
        key = str(payload["incident"])
        if not await acquire_incident_lock(key, s.investigation_timeout_s + 60):
            log.info("worker.investigation_already_running", incident=key)
            return
        try:
            await _settle(key)
            result = await asyncio.wait_for(
                inv.investigate(key, bool(payload.get("rerun"))), timeout=s.investigation_timeout_s
            )
            outcome = result.get("conclusion", {}).get("outcome")
            log.info("worker.investigation_done", incident=key, outcome=outcome, thread=result["thread_id"])
            if outcome == "root_cause_identified" and s.auto_plan_remediation:
                await enqueue_job("remediate", {"incident": key})
        except TimeoutError:
            await _fail(key, f"investigation exceeded {s.investigation_timeout_s}s")
        except Exception as e:
            log.exception("worker.investigation_crashed", incident=key)
            await _fail(key, f"investigation error: {type(e).__name__}: {str(e)[:300]}")
        finally:
            await release_incident_lock(key)
        return
    if kind == "remediate":
        key = str(payload["incident"])
        try:
            await inv.remediate(key)
        except Exception as e:
            log.exception("worker.remediation_crashed", incident=key)
            await _fail(key, f"remediation error: {type(e).__name__}: {str(e)[:300]}")
        return
    if kind == "approval":
        # The API validated the decision (role, TTL, digest) and recorded it before enqueueing this job.
        key = str(payload["incident"])
        try:
            await inv.resume(str(payload["thread"]), dict(payload["decision"]))
        except Exception as e:
            log.exception("worker.remediation_crashed", incident=key)
            await _fail(key, f"remediation error: {type(e).__name__}: {str(e)[:300]}")
        return
    if kind == "memorise":
        from aegis.knowledge.memory import memorise_incident  # Phase 7

        await memorise_incident(str(payload["incident"]), payload.get("user_id"))
        return
    log.warning("worker.unknown_job", kind=kind)


async def run_worker() -> None:
    configure_logging()
    from aegis.sentinel.registry import apply_champion

    apply_champion(get_settings())  # recovery verification uses the same detection threshold as the Sentinel
    s = get_settings()
    global OWNER
    consumer = f"{socket.gethostname()}-{os.getpid()}"
    OWNER = f"{consumer}-{uuid.uuid4().hex[:8]}"  # a restarted container can reuse hostname and pid
    await ensure_job_group()
    r = get_redis()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):  # not available on Windows event loops
            loop.add_signal_handler(sig, stop.set)

    # Jobs run concurrently (bounded): a remediation waiting out its recovery window must not hold up
    # the next investigation. Each job is acknowledged only after it has been handled.
    slots = asyncio.Semaphore(s.worker_concurrency)
    running: set[asyncio.Task[None]] = set()
    in_flight: set[str] = set()

    async def one(inv: Investigator, msg_id: str, fields: dict[str, str]) -> None:
        try:
            await handle_job(inv, fields.get("kind", ""), json.loads(fields.get("payload", "{}")))
        except Exception:
            log.exception("worker.job_failed", id=msg_id)
        finally:
            slots.release()
            in_flight.discard(msg_id)
            try:
                await r.xack(JOBS_STREAM, JOBS_GROUP, msg_id)
            except (
                RedisError,
                OSError,
            ) as e:  # unacknowledged jobs are reclaimed later; never crash the task
                log.warning("worker.ack_failed", id=msg_id, error=type(e).__name__)

    async def touch() -> None:
        # Keep our running jobs' idle time low so no other worker mistakes them for abandoned ones.
        while not stop.is_set():
            with contextlib.suppress(RedisError, OSError):
                await mark_alive()
            await asyncio.sleep(TOUCH_S)
            if in_flight:
                with contextlib.suppress(RedisError, OSError):
                    await r.xclaim(JOBS_STREAM, JOBS_GROUP, consumer, 0, list(in_flight), justid=True)

    async def reclaim() -> list[Any]:
        try:
            claimed = await r.xautoclaim(JOBS_STREAM, JOBS_GROUP, consumer, CLAIM_IDLE_MS, "0-0", count=50)
        except (RedisError, OSError) as e:
            log.warning("worker.reclaim_failed", error=type(e).__name__)
            return []
        entries = [e for e in (claimed[1] if claimed else []) if e and e[1] and e[0] not in in_flight]
        entries = await drop_poison_jobs(r, entries)
        if entries:
            log.warning("worker.reclaimed", jobs=[e[0] for e in entries])
        return entries

    async def serve(inv: Investigator) -> None:
        log.info("worker.started", consumer=consumer)
        backlog: list[Any] = await reclaim()
        last_reclaim = loop.time()
        toucher = asyncio.create_task(touch())
        while not stop.is_set():
            beat()
            if not backlog and loop.time() - last_reclaim >= RECLAIM_S:
                backlog = await reclaim()
                last_reclaim = loop.time()
            if backlog:
                entries, backlog = backlog, []
            else:
                try:
                    resp: Any = await r.xreadgroup(
                        JOBS_GROUP, consumer, {JOBS_STREAM: ">"}, count=4, block=5000
                    )
                except (RedisError, OSError) as e:  # transient: Redis restarting, network blip
                    log.warning("worker.redis_unavailable", error=f"{type(e).__name__}: {e}"[:200])
                    await asyncio.sleep(2)
                    continue
                entries = [e for _, msgs in (resp or []) for e in msgs]
            for msg_id, fields in entries:
                await slots.acquire()
                in_flight.add(msg_id)
                t = asyncio.create_task(one(inv, msg_id, fields))
                running.add(t)
                t.add_done_callback(running.discard)
        toucher.cancel()
        if running:
            await asyncio.wait(running, timeout=30)

    try:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

        async with AsyncPostgresSaver.from_conn_string(_pg_dsn(s.database_url)) as saver:
            await saver.setup()
            await serve(Investigator(saver))
    finally:
        await close_redis()
        await dispose_engine()
