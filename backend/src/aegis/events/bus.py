"""Event bus on Redis Streams.

* ``aegis:events`` — every UI-relevant event; the SSE endpoint reads it with XREAD, and the Redis stream
  entry ID doubles as the SSE ``id`` so clients resume exactly where they left off (``Last-Event-ID``).
* ``aegis:jobs`` — work for the orchestrator, consumed through a consumer group so each job is processed
  by exactly one worker and unacknowledged jobs are reclaimed after a crash.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import redis.asyncio as aioredis

from aegis.core.config import get_settings
from aegis.core.hashing import canonical_json

EVENTS_STREAM = "aegis:events"
JOBS_STREAM = "aegis:jobs"
JOBS_GROUP = "orchestrators"
EVENTS_MAXLEN = 20_000

_client: aioredis.Redis | None = None


def get_redis() -> aioredis.Redis:
    global _client
    if _client is None:
        # redis-py 8 defaults socket_timeout to 5 s, which races the worker's 5 s blocking XREADGROUP and
        # crashed the worker whenever the queue was idle (observed live: 28 restarts). Reads must outlast blocks.
        _client = aioredis.from_url(
            get_settings().redis_url,
            decode_responses=True,
            socket_timeout=30,
            socket_connect_timeout=5,
            health_check_interval=30,
        )
    return _client


async def close_redis() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
    _client = None


async def publish(event_type: str, data: dict[str, Any]) -> str:
    """Publish a UI event. Returns the stream id."""
    r = get_redis()
    return str(
        await r.xadd(
            EVENTS_STREAM,
            {"type": event_type, "data": canonical_json(data)},
            maxlen=EVENTS_MAXLEN,
            approximate=True,
        )
    )


async def read_events(
    last_id: str = "$", block_ms: int = 15_000
) -> AsyncIterator[tuple[str, str, dict[str, Any]]]:
    """Yield (id, type, data) forever, starting after ``last_id`` ("$" = only new events)."""
    r = get_redis()
    cursor = last_id
    while True:
        resp: Any = await r.xread({EVENTS_STREAM: cursor}, block=block_ms, count=100)
        if not resp:
            yield ("", "keepalive", {})
            continue
        for _stream, entries in resp:
            for entry_id, fields in entries:
                cursor = entry_id
                yield entry_id, fields["type"], json.loads(fields["data"])


async def enqueue_job(kind: str, payload: dict[str, Any]) -> str:
    r = get_redis()
    return str(await r.xadd(JOBS_STREAM, {"kind": kind, "payload": canonical_json(payload)}, maxlen=10_000))


async def ensure_job_group() -> None:
    r = get_redis()
    try:
        await r.xgroup_create(JOBS_STREAM, JOBS_GROUP, id="0", mkstream=True)
    except aioredis.ResponseError as e:
        if "BUSYGROUP" not in str(e):
            raise
