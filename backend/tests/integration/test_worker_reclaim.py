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
