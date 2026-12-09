"""Fixed-window rate limiting in Redis (per identity per minute). Fails open if Redis is unavailable,
because the alert path must keep working during an incident; the failure is logged."""

from __future__ import annotations

import time

from aegis.core.errors import RateLimited
from aegis.core.logging import get_logger
from aegis.events.bus import get_redis

log = get_logger(__name__)


async def check_rate(identity: str, limit_per_minute: int, scope: str = "api") -> None:
    window = int(time.time() // 60)
    key = f"aegis:rl:{scope}:{identity}:{window}"
    try:
        r = get_redis()
        pipe = r.pipeline()
        pipe.incr(key)
        pipe.expire(key, 90)
        count, _ = await pipe.execute()
    except Exception as e:
        log.warning("ratelimit.unavailable", error=str(e))
        return
    if int(count) > limit_per_minute:
        raise RateLimited("Too many requests; slow down.", details={"limit_per_minute": limit_per_minute})
