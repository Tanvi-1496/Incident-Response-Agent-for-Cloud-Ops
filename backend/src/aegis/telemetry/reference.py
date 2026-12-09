"""Reference baselines: what a service's signal looks like when no incident is disturbing it.

Excluding disturbed windows (``disturbance.py``) keeps a baseline clean, but incidents that come close together
(repeated demo runs, a flapping fault) can leave no undisturbed point in the look-back at all. Measured live:
from 16:06 to 19:55 one merged window covered every inventory point, so recovery verification could only say
"insufficient data". The Sentinel therefore summarises each signal whenever it has enough undisturbed points
and stores that summary; verification and the Sentinel's confirmation fall back to it, and say so.

A reference is a robust summary (median and MAD-based scale) with its sample size and the span it came from.
It expires after ``MAX_AGE``: load patterns drift, and a stale reference is worse than an honest "insufficient".
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import timedelta
from typing import Any

import numpy as np

KEY = "aegis:baseline:{service}:{signal}"
MIN_POINTS = 80  # 20 minutes at the Sentinel's 15 s step
USE_POINTS = 240
MAX_AGE = timedelta(hours=6)


@dataclass(frozen=True)
class Reference:
    median: float
    scale: float
    n: int
    start: float  # epoch seconds of the first and last point summarised
    end: float

    def describe(self) -> str:
        from datetime import UTC, datetime

        fmt = "%H:%M"
        a = datetime.fromtimestamp(self.start, UTC).strftime(fmt)
        b = datetime.fromtimestamp(self.end, UTC).strftime(fmt)
        return f"reference baseline from {a} to {b} UTC ({self.n} undisturbed points)"


def robust(values: np.ndarray) -> tuple[float, float]:
    """Median and a MAD-based scale with small floors, as every AEGIS band uses."""
    med = float(np.median(values))
    scale = max(float(np.median(np.abs(values - med))) * 1.4826, abs(med) * 0.01, 1e-9)
    return med, scale


def summarise(clean: list[list[float]]) -> Reference | None:
    """A reference from undisturbed points, or None with too few of them. Pure."""
    pts = [p for p in clean if np.isfinite(p[1])][-USE_POINTS:]
    if len(pts) < MIN_POINTS:
        return None
    med, scale = robust(np.array([v for _, v in pts], dtype=float))
    return Reference(med, scale, len(pts), float(pts[0][0]), float(pts[-1][0]))


async def save(redis: Any, service: str, signal: str, ref: Reference) -> None:
    await redis.set(
        KEY.format(service=service, signal=signal),
        json.dumps(asdict(ref)),
        ex=int(MAX_AGE.total_seconds()),
    )


async def load(redis: Any, service: str, signal: str) -> Reference | None:
    raw = await redis.get(KEY.format(service=service, signal=signal))
    if not raw:
        return None
    try:
        return Reference(**json.loads(raw))
    except (TypeError, ValueError):
        return None
