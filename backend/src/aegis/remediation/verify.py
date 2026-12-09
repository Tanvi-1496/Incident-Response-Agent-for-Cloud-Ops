"""Independent recovery verification.

After an action, AEGIS does not trust the executor's "succeeded": it re-collects the signals the action is
meant to fix (``ActionSpec.fixes``) through the same evidence catalogue the investigation used, records them in
the Evidence Ledger, and judges each one against the baseline from *before the incident began*, with the same
robust band and practical floors the Sentinel uses. The verdict is computed from exactly the ledgered data.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any

import numpy as np

from aegis.telemetry.disturbance import Window, undisturbed
from aegis.telemetry.reference import Reference, robust
from aegis.telemetry.summarise import ABS_FLOOR

MIN_RECENT = 4  # points after the settle time needed to judge (one minute at a 15 s step)
MAX_BAD_FRACTION = 0.2
BASELINE_SEARCH = timedelta(hours=3)  # how far back to look for undisturbed baseline points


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
    exclude: Sequence[Window] = (),
    reference: Reference | None = None,
) -> tuple[str, dict[str, Any]]:
    """Pure: are the points after ``settle_from`` back inside the pre-incident band?

    For a bounded resource (``saturation`` set), a point at capacity is bad whatever the band says:
    a pre-incident window that overlaps an earlier fault can widen the band past the resource's
    whole range, and "still at 100 %" must never pass as recovered.

    Points inside ``exclude`` (windows disturbed by other incidents and their recovery) are not baseline:
    the baseline is the newest 120 undisturbed points before ``baseline_end``, or, with fewer than 20 of them,
    the stored ``reference`` (the Sentinel's summary of the last undisturbed period)."""
    pre = [[t, v] for t, v in points if t < baseline_end and np.isfinite(v)]
    clean = undisturbed(pre, exclude)
    before = np.array([v for _t, v in clean][-120:], dtype=float)
    excluded = len(pre) - len(clean)
    recent = np.array([v for t, v in points if t >= settle_from and np.isfinite(v)], dtype=float)
    if len(before) >= 20:
        med, scale = robust(before)
        source, n_base = "undisturbed", len(before)
    elif reference is not None:  # incidents back to back: the Sentinel's stored undisturbed summary
        med, scale = reference.median, reference.scale
        source, n_base = reference.describe(), reference.n
    else:
        source, n_base = "", len(before)
    if not source or len(recent) < MIN_RECENT:
        return "insufficient_data", {
            "baseline_points": n_base,
            "recent_points": len(recent),
            "excluded_points": excluded,
        }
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
        "baseline_points": n_base,
        "baseline_source": source,
        "excluded_points": excluded,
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
    from aegis.events.bus import get_redis
    from aegis.telemetry.disturbance import disturbed_windows
    from aegis.telemetry.reference import load as load_reference

    collector = EvidenceCollector(incident_id, "verification", agent_run_id)
    # Search back far enough to find an undisturbed baseline even when incidents come close together.
    start = baseline_end - BASELINE_SEARCH
    async with session_scope() as db:
        exclude = await disturbed_windows(db, component, start, baseline_end, exclude_incident=incident_id)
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
            exclude,
            await load_reference(get_redis(), component, sig),
        )
        skipped = (
            f"; {d['excluded_points']} baseline point(s) skipped as disturbed by earlier incidents"
            if d.get("excluded_points")
            else ""
        )
        detail = (
            f"now {d['recent']:.4g} vs pre-incident {d['baseline']:.4g} (band ±{d['band']:.3g}), "
            f"{d['bad_fraction']:.0%} of points since settle outside{skipped}"
            + ("" if d.get("baseline_source") == "undisturbed" else f"; baseline: {d.get('baseline_source')}")
            if "recent" in d
            else f"{d['recent_points']} point(s) since settle, {d['baseline_points']} undisturbed baseline{skipped}"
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
