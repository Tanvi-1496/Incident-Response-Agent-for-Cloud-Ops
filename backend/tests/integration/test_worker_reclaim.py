"""Jobs abandoned by a replaced worker are reclaimed while the new worker runs, not only at its start-up."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from aegis.events.bus import JOBS_GROUP, JOBS_STREAM, enqueue_job, ensure_job_group, get_redis
from aegis.orchestration import worker

pytestmark = pytest.mark.integration


async def test_job_left_by_a_dead_consumer_is_reclaimed(db: None, monkeypatch: pytest.MonkeyPatch) -> None:
    handled: list[tuple[str, dict[str, Any]]] = []
    done = asyncio.Event()

    async def fake_handle(_inv: Any, kind: str, payload: dict[str, Any]) -> None:
        handled.append((kind, payload))
        done.set()

    monkeypatch.setattr(worker, "handle_job", fake_handle)
    monkeypatch.setattr(worker, "CLAIM_IDLE_MS", 300)
    monkeypatch.setattr(worker, "RECLAIM_S", 0.2)
    monkeypatch.setattr(worker, "configure_logging", lambda: None)

    await ensure_job_group()
    r = get_redis()
    # A consumer takes the job and dies without acking; the new worker starts at once, so at its start-up
    # the job is not yet idle long enough to be reclaimed (the live failure: a worker container replaced
    # two minutes after reading a job; the job then stayed pending for good).
    await enqueue_job("investigate", {"incident": "INC-0001"})
    got = await r.xreadgroup(JOBS_GROUP, "dead-consumer-1", {JOBS_STREAM: ">"}, count=1)
    assert got, "the dead consumer should have taken the job"
    task = asyncio.create_task(worker.run_worker())
    try:
        await asyncio.wait_for(done.wait(), timeout=15)
    finally:
        task.cancel()
        with pytest.raises((asyncio.CancelledError, Exception)):
            await task
    assert handled == [("investigate", {"incident": "INC-0001"})]
    pending = await get_redis().xpending(JOBS_STREAM, JOBS_GROUP)
    assert pending["pending"] == 0


async def test_a_dead_workers_incident_lock_is_taken_over_regression_2026_12_10(db: None) -> None:
    """A replaced worker left its lock; the reclaimed job saw "already running" and INC-0029 was never investigated."""
    from aegis.events.bus import get_redis
    from aegis.orchestration.worker import (
        ALIVE_PREFIX,
        LOCK_PREFIX,
        acquire_incident_lock,
        release_incident_lock,
    )

    r = get_redis()
    lock = f"{LOCK_PREFIX}INC-0042"
    await r.set(lock, "old-container-7-deadbeef", ex=600)  # holder has no liveness key: it is gone
    assert await acquire_incident_lock("INC-0042", 600)
    assert (await r.get(lock)) == worker.OWNER

    await r.set(lock, "7", ex=600)  # a lock written by an older release (bare pid) is treated the same way
    assert await acquire_incident_lock("INC-0042", 600)

    await r.set(lock, "busy-worker", ex=600)
    await r.set(f"{ALIVE_PREFIX}busy-worker", "1", ex=60)  # a live holder is respected
    assert not await acquire_incident_lock("INC-0042", 600)
    await release_incident_lock("INC-0042")  # only the holder may release
    assert (await r.get(lock)) == "busy-worker"

    await r.delete(lock)
    assert await acquire_incident_lock("INC-0042", 600)
    assert not await acquire_incident_lock("INC-0042", 600)  # this worker already runs it: no second run
    await release_incident_lock("INC-0042")
    assert await r.get(lock) is None
