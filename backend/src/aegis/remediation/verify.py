"""Independent recovery verification.

After an action, AEGIS does not trust the executor's "succeeded": it re-collects the signals the action is
meant to fix (``ActionSpec.fixes``) through the same evidence catalogue the investigation used, records them in
the Evidence Ledger, and judges each one against the baseline from *before the incident began*, with the same
robust band and practical floors the Sentinel uses. The verdict is computed from exactly the ledgered data.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any

import numpy as np

from aegis.telemetry.summarise import ABS_FLOOR

MIN_RECENT = 4  # points after the settle time needed to judge (one minute at a 15 s step)
MAX_BAD_FRACTION = 0.2


@dataclass
class SignalVerdict:
    signal: str
    status: str  # recovered | still_degraded | insufficient_data | no_data
    baseline: float | None
    recent: float | None
    band: float | None
    bad_fraction: float | None
    was_degraded: bool
    evidence: str | None
    detail: str


def judge(
    points: list[list[float]],
    baseline_end: float,
    settle_from: float,
    unit: str,
    worse_when: str,
    threshold: float,
    floor: float | None = None,
    saturation: float | None = None,
) -> tuple[str, dict[str, Any]]:
    """Pure: are the points after ``settle_from`` back inside the pre-incident band?

    For a bounded resource (``saturation`` set), a point at capacity is bad whatever the band says:
    a pre-incident window that overlaps an earlier fault can widen the band past the resource's
    whole range, and "still at 100 %" must never pass as recovered."""
    before = np.array([v for t, v in points if t < baseline_end and np.isfinite(v)][-120:], dtype=float)
    recent = np.array([v for t, v in points if t >= settle_from and np.isfinite(v)], dtype=float)
    if len(before) < 20 or len(recent) < MIN_RECENT:
        return "insufficient_data", {"baseline_points": len(before), "recent_points": len(recent)}
    med = float(np.median(before))
    scale = max(float(np.median(np.abs(before - med))) * 1.4826, abs(med) * 0.01, 1e-9)
    floor = ABS_FLOOR.get(unit, 0.0) if floor is None else floor
    band = max(threshold * scale, floor)
    dev = recent - med
    bad = (
        dev > band if worse_when == "higher" else -dev > band if worse_when == "lower" else np.abs(dev) > band
    )
    if saturation is not None:
        bad = bad | (recent >= saturation)
    frac = float(bad.mean())
    ok = frac <= MAX_BAD_FRACTION and not bool(bad[-1])
    return ("recovered" if ok else "still_degraded"), {
        "baseline": med,
        "recent": float(np.median(recent)),
        "band": band,
        "bad_fraction": frac,
    }


def overall(verdicts: list[SignalVerdict]) -> str:
    """verified: every signal that was degraded has recovered (and none got worse).
    failed: any degraded signal is still degraded. inconclusive: not enough data to say either."""
    relevant = [v for v in verdicts if v.was_degraded] or verdicts
    if any(v.status == "still_degraded" for v in verdicts):
        return "failed"
    if relevant and all(v.status == "recovered" for v in relevant):
        return "verified"
    return "inconclusive"


async def verify_recovery(
    incident_id: Any,
    component: str,
    signals: tuple[str, ...] | list[str],
    degraded: set[str],
    baseline_end: datetime,
    settle_from: datetime,
    now: datetime,
    threshold: float,
    agent_run_id: Any = None,
) -> list[SignalVerdict]:
    from sqlalchemy import select

    from aegis.db.models import EvidenceItem
    from aegis.db.session import session_scope
    from aegis.telemetry.catalogue import get_template
    from aegis.telemetry.evidence import EvidenceCollector

    floors = {"db_pool_utilisation": 0.25}  # same practical floor as the Sentinel's watch
    collector = EvidenceCollector(incident_id, "verification", agent_run_id)
    start = baseline_end - timedelta(minutes=30)
    # Keep the query under ~1,000 points however long the incident ran.
    step_s = max(15, int((now - start).total_seconds() / 1000))
    out: list[SignalVerdict] = []
    for sig in signals:
        t = get_template(sig)
        ev = await collector.collect(
            sig, {"service": component}, start, now, anchor=baseline_end, step_s=step_s
        )
        if ev is None:
            out.append(
                SignalVerdict(
                    sig, "no_data", None, None, None, None, sig in degraded, None, "backend unavailable"
                )
            )
            continue
        async with session_scope() as db:
            raw = (
                await db.execute(select(EvidenceItem.result).where(EvidenceItem.key == ev.key))
            ).scalar_one()
        series = raw.get("series", [])
        if not series:
            out.append(
                SignalVerdict(sig, "no_data", None, None, None, None, sig in degraded, ev.key, "no series")
            )
            continue
        status, d = judge(
            series[0]["points"],
            baseline_end.timestamp(),
            settle_from.timestamp(),
            t.unit,
            t.worse_when,
            threshold,
            floors.get(sig),
            t.saturation,
        )
        detail = (
            f"now {d['recent']:.4g} vs pre-incident {d['baseline']:.4g} (band ±{d['band']:.3g}), "
            f"{d['bad_fraction']:.0%} of points since settle outside"
            if "recent" in d
            else f"{d['recent_points']} point(s) since settle, {d['baseline_points']} baseline"
        )
        out.append(
            SignalVerdict(
                sig,
                status,
                d.get("baseline"),
                d.get("recent"),
                d.get("band"),
                d.get("bad_fraction"),
                sig in degraded,
                ev.key,
                detail,
            )
        )
    return out


def as_dicts(vs: list[SignalVerdict]) -> list[dict[str, Any]]:
    return [asdict(v) for v in vs]
