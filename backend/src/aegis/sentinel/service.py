"""Sentinel: watches every Meridian service's key signals and raises alerts that Prometheus rules would miss.

Static thresholds catch "error rate above 5%". Sentinel catches "error rate is ten times its normal level but
still under 5%", a pool creeping towards exhaustion, or memory that keeps growing. It never uses an LLM.

Each cycle: discover services → fetch the last ``sentinel_lookback_minutes`` of each signal through the
allowlisted query catalogue → run the detectors → open or resolve alerts through the same ingestion path as
Alertmanager (fingerprinting, dedup, grouping, investigation job).
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np

from aegis.changes.service import scan_versions
from aegis.core.clock import utcnow
from aegis.core.config import get_settings
from aegis.core.heartbeat import beat
from aegis.core.logging import configure_logging, get_logger
from aegis.db.session import session_scope
from aegis.events.bus import enqueue_job, get_redis, publish
from aegis.incidents.schemas import AlertEvent
from aegis.incidents.service import ingest_alert
from aegis.sentinel.detectors import Drift, Ensemble, alarms, ensemble_for
from aegis.sentinel.registry import apply_champion, detection_config
from aegis.telemetry.backends import TelemetryBackend, TelemetryUnavailable, get_backend
from aegis.telemetry.catalogue import get_template
from aegis.telemetry.disturbance import Window, disturbed_windows, undisturbed
from aegis.telemetry.reference import Reference, robust
from aegis.telemetry.reference import load as load_reference
from aegis.telemetry.reference import save as save_reference
from aegis.telemetry.reference import summarise as summarise_reference
from aegis.telemetry.summarise import ABS_FLOOR

log = get_logger(__name__)
STATE_KEY = "aegis:sentinel:state"
REFERENCE_REFRESH_S = 300
CHANGE_SCAN_S = 60


@dataclass(frozen=True)
class Watch:
    template: str
    alertname: str
    severity: str
    drift: bool = False  # also run the drift detector (slow leaks)
    floor: float | None = None  # practical-significance floor overriding the unit default
    routine: bool = False  # a new alarm must exceed the level the signal routinely held (bounded resources)


WATCHES = (
    Watch("error_ratio", "AnomalousErrorRate", "sev2"),
    Watch("latency_p95", "AnomalousLatency", "sev3"),
    # Pools are small (Meridian: 5 connections), so utilisation moves in 20% steps; one connection more or
    # less is not an incident. Measured live: a 0.6 -> 0.8 step raised a false alarm with the 1% default.
    # Restarts empty a pool, and the refill back to its everyday level looks like a step up to the drift
    # detector. Replayed over 2026-12-09: three orders alarms at 80%, the level orders held for 61-71% of
    # the look-back, while every point was inside another incident's window, so no undisturbed baseline
    # could refute them. `routine` drops those; a saturated pool always counts.
    Watch("db_pool_utilisation", "AnomalousPoolUtilisation", "sev3", drift=True, floor=0.25, routine=True),
    Watch("memory_rss", "AnomalousMemoryGrowth", "sev3", drift=True),
    Watch("cpu_usage", "AnomalousCPU", "sev3"),
)


@dataclass
class Assessment:
    anomalous: bool
    detector: str | None
    since: float | None  # timestamp of the first alarmed point of the current run
    value: float
    expected: float | None
    score: float


def assess(
    points: list[list[float]],
    unit: str,
    worse_when: str,
    *,
    threshold: float,
    persistence: int,
    drift: bool = False,
    period: int | None = None,
    floor: float | None = None,
) -> Assessment:
    """Is the newest point part of a sustained, practically significant anomaly? Pure function."""
    ts = np.array([p[0] for p in points], dtype=float)
    x = np.array([p[1] for p in points], dtype=float)
    if len(x) < 60 or not np.isfinite(x[-1]):
        return Assessment(False, None, None, float(x[-1]) if len(x) else float("nan"), None, 0.0)
    floor = ABS_FLOOR.get(unit, 0.0) if floor is None else floor
    direction = worse_when if worse_when in ("higher", "lower") else "either"
    candidates: list[tuple[str, Ensemble | Drift]] = [("ensemble", ensemble_for(period))]
    if drift:
        candidates.append(("drift", Drift()))
    for name, det in candidates:
        score, expected = det.score(x)
        flags = alarms(x, score, expected, threshold, persistence, direction, floor)  # type: ignore[arg-type]
        if flags[-1]:
            start = len(flags) - 1
            while start > 0 and flags[start - 1]:
                start -= 1
            # The alarm needs `persistence` points to confirm; the anomaly began at the first of them.
            start = max(0, start - (persistence - 1))
            exp = float(expected[-1]) if np.isfinite(expected[-1]) else None
            return Assessment(True, name, float(ts[start]), float(x[-1]), exp, float(score[-1]))
    return Assessment(False, None, None, float(x[-1]), None, 0.0)


def still_anomalous(
    points: list[list[float]],
    since: float,
    unit: str,
    worse_when: str,
    *,
    threshold: float,
    persistence: int,
    floor: float | None = None,
    saturation: float | None = None,
    reference: Reference | None = None,
) -> bool:
    """Is an open anomaly still going? Judged against the baseline frozen *before* it began.

    The detectors' adaptive baselines absorb a sustained fault within minutes, so re-running them would
    "resolve" an incident that is still happening. Instead: are the newest ``persistence`` points still
    outside the pre-onset band (threshold robust sigma, and the unit's practical floor)?
    """
    before = np.array([v for t, v in points if t < since and np.isfinite(v)][-120:], dtype=float)
    recent = np.array([v for t, v in points if t >= since and np.isfinite(v)][-persistence:], dtype=float)
    if len(recent) < persistence:
        return True  # not enough data to call it over; keep it open
    if len(before) >= 20:
        med, scale = robust(before)
    elif reference is not None:  # no usable history before the onset: the stored undisturbed summary
        med, scale = reference.median, reference.scale
    else:
        return True
    floor = ABS_FLOOR.get(unit, 0.0) if floor is None else floor
    dev = recent - med
    if worse_when == "higher":
        out = (dev > threshold * scale) & (dev >= floor)
    elif worse_when == "lower":
        out = (-dev > threshold * scale) & (-dev >= floor)
    else:
        out = (np.abs(dev) > threshold * scale) & (np.abs(dev) >= floor)
    if saturation is not None and worse_when == "higher":
        # A bounded resource at capacity is anomalous whatever the band says (a pool steady at 4 of 5 that
        # reaches 5 of 5 moves less than the practical floor, yet requests now queue for a connection).
        out = out | (recent >= saturation)
    return bool(out.all())


def confirmed_against_undisturbed(
    points: list[list[float]],
    since: float,
    windows: list[Window],
    unit: str,
    worse_when: str,
    *,
    threshold: float,
    persistence: int,
    floor: float | None = None,
    saturation: float | None = None,
    reference: Reference | None = None,
) -> bool:
    """Is a new detection still anomalous against a baseline with other incidents' windows removed?

    The detectors' adaptive baselines learn whatever the lookback held, including an earlier fault or the
    restart that fixed it. Before opening an incident, the newest points are compared with the undisturbed
    points before the onset, or, when there are too few, with the stored reference baseline. With neither it
    cannot judge, and the detection stands: a missed incident costs more than a false alarm the Tribunal can
    refute."""
    if not windows:
        return True
    kept = [p for p in points if p[0] >= since or not any(a <= p[0] < b for a, b in windows)]
    return still_anomalous(
        kept,
        since,
        unit,
        worse_when,
        threshold=threshold,
        persistence=persistence,
        floor=floor,
        saturation=saturation,
        reference=reference,
    )


ROUTINE_HISTORY = timedelta(hours=24)  # how far back a bounded resource's everyday level is learned
ROUTINE_STEP_S = 300


def above_routine_level(
    points: list[list[float]],
    since: float,
    persistence: int,
    saturation: float | None = None,
    history: list[list[float]] | None = None,
) -> bool:
    """Is a new detection above the level the signal routinely holds? Pure.

    A bounded resource that returns to its everyday level after a dip (a restart empties a connection pool,
    which then refills) is not an incident, however much the dip moved the detectors' baselines. The newest
    ``persistence`` points must all exceed the routine level: the median of every point before the onset in the
    look-back, disturbed or not, or, if higher, the median of the longer ``history`` before the onset. The
    look-back alone is not enough after a cold start (live 2026-12-10, INC-0027: orders warmed from 40% to its
    everyday 80% over half an hour, and the 90-minute look-back held only the warm-up). A resource at saturation
    always counts. With too little history it cannot judge, and the detection stands."""
    recent = np.array([v for t, v in points if t >= since and np.isfinite(v)][-persistence:], dtype=float)
    if len(recent) < persistence:
        return True
    if saturation is not None and bool((recent >= saturation).all()):
        return True
    levels = []
    for series in (points, history or []):
        before = np.array([v for t, v in series if t < since and np.isfinite(v)], dtype=float)
        if len(before) >= 20:
            levels.append(float(np.median(before)))
    if not levels:
        return True
    return bool((recent > max(levels)).all())


def _fmt(v: float | None, unit: str) -> str:
    if v is None:
        return "?"
    if unit == "ratio":
        return f"{v:.1%}"
    if unit == "bytes":
        return f"{v / 1e6:.0f} MB"
    if unit == "s":
        return f"{v * 1000:.0f} ms"
    return f"{v:.3g} {unit}".strip()


async def _services(backend: TelemetryBackend, now: datetime) -> list[tuple[str, str | None]]:
    t = get_template("service_inventory")
    res = await backend.fetch(t, t.render({}), {}, now - timedelta(minutes=5), now, 60)
    out = {(s["labels"].get("service", ""), s["labels"].get("namespace")) for s in res.get("series", [])}
    return sorted((svc, ns) for svc, ns in out if svc)


async def _raise(alert: AlertEvent) -> str | None:
    async with session_scope() as db:
        inc, created, reinvestigate = await ingest_alert(db, alert)
        key = inc.key if inc else None
    if (created or reinvestigate) and key:
        await enqueue_job("investigate", {"incident": key, "rerun": reinvestigate})
    return key


SLO_STATE_KEY = "aegis:slo:state"
SLO_EVERY_S = 300


async def slo_cycle(backend: TelemetryBackend, now: datetime, summary: dict[str, Any]) -> None:
    """Early warnings from the SLO burn-rate forecaster (slo/forecast.py), at most every SLO_EVERY_S.

    A page- or ticket-level burn raises ``SLOBudgetBurn`` once (a pre-incident, investigated like any alert);
    it resolves when the burn is back within budget. Not enough data is never a reason to alert."""
    from aegis.slo.forecast import evaluate_all

    r = get_redis()
    if not await r.set("aegis:slo:scan", "1", ex=SLO_EVERY_S, nx=True):
        return
    try:
        rows = await evaluate_all(now, backend)
    except TelemetryUnavailable as e:
        summary["errors"].append(f"slo: {e}")
        return
    for ev in rows:
        field = ev["slo"]
        prev = await r.hget(SLO_STATE_KEY, field)
        labels = {"slo": field, "source": "sentinel", "signal": "slo_burn"}
        if ev["level"] in ("page", "ticket"):
            if prev is None:
                hours = (ev["exhaustion_s"] or 0) / 3600
                await _raise(
                    AlertEvent(
                        source="sentinel",
                        alertname="SLOBudgetBurn",
                        severity="sev2" if ev["level"] == "page" else "sev3",
                        service=ev["service"],
                        namespace="meridian",
                        labels=labels,
                        annotations={
                            "summary": f"{field}: {ev['level']}-level error-budget burn"
                            + (
                                f"; budget exhausted in ~{hours:.1f} h at the current rate"
                                if ev["exhaustion_s"]
                                else ""
                            ),
                            "description": "Early warning from the AEGIS SLO burn-rate forecaster "
                            f"(burn {ev['burn']}; budget left {ev['budget_remaining']}).",
                        },
                        starts_at=now,
                    )
                )
                await r.hset(SLO_STATE_KEY, field, now.isoformat())
                summary.setdefault("slo", []).append({"slo": field, "level": ev["level"]})
        elif prev is not None and ev["level"] == "ok":
            await _raise(
                AlertEvent(
                    source="sentinel",
                    alertname="SLOBudgetBurn",
                    status="resolved",
                    severity="sev3",
                    service=ev["service"],
                    namespace="meridian",
                    labels=labels,
                    starts_at=datetime.fromisoformat(prev.decode() if isinstance(prev, bytes) else prev),
                    ends_at=now,
                )
            )
            await r.hdel(SLO_STATE_KEY, field)


async def run_cycle(backend: TelemetryBackend | None = None, now: datetime | None = None) -> dict[str, Any]:
    """One pass over every service and signal. Returns what it saw (for logs and tests)."""
    s = get_settings()
    backend = backend or get_backend()
    now = now or utcnow()
    r = get_redis()
    start = now - timedelta(minutes=s.sentinel_lookback_minutes)
    dc = detection_config(s)
    summary: dict[str, Any] = {"services": 0, "anomalies": [], "resolved": [], "suppressed": [], "errors": []}
    try:
        services = await _services(backend, now)
    except TelemetryUnavailable as e:
        summary["errors"].append(f"service discovery: {e}")
        return summary
    summary["services"] = len(services)
    await slo_cycle(backend, now, summary)
    for svc, ns in services:
        windows: list[Window] | None = None  # loaded on the first new detection for this service
        # Refresh this service's reference baselines at most every REFERENCE_REFRESH_S (Redis-throttled).
        refresh_refs = bool(
            await r.set(f"aegis:baseline:refresh:{svc}", "1", ex=REFERENCE_REFRESH_S, nx=True)
        )
        if refresh_refs:
            async with session_scope() as db:
                windows = await disturbed_windows(db, svc, start, now)
        if await r.set(f"aegis:changes:scan:{svc}", "1", ex=CHANGE_SCAN_S, nx=True):
            # Change Intelligence from telemetry: a new build_info version series is a deployment.
            try:
                bi = get_template("build_info")
                res_bi = await backend.fetch(
                    bi, bi.render({"service": svc}), {"service": svc}, start, now, 60
                )
                async with session_scope() as db:
                    found = await scan_versions(r, db, svc, ns, res_bi.get("series", []))
                if found:
                    summary.setdefault("deployments", []).append({"service": svc, "versions": found})
            except TelemetryUnavailable as e:
                summary["errors"].append(f"{svc}:build_info: {e}")
        for w in WATCHES:
            t = get_template(w.template)
            field = f"{svc}:{w.template}"
            try:
                res = await backend.fetch(
                    t, t.render({"service": svc}), {"service": svc}, start, now, s.sentinel_step_s
                )
            except TelemetryUnavailable as e:
                summary["errors"].append(f"{field}: {e}")
                continue
            series = res.get("series", [])
            if not series:
                continue
            a = assess(
                series[0]["points"],
                t.unit,
                t.worse_when,
                threshold=dc.threshold,
                persistence=dc.persistence,
                drift=w.drift,
                floor=w.floor,
            )
            if refresh_refs and windows is not None:
                ref_new = summarise_reference(undisturbed(series[0]["points"], windows))
                if ref_new is not None:
                    await save_reference(r, svc, w.template, ref_new)
                    summary.setdefault("references", []).append(field)
            prev_raw = await r.hget(STATE_KEY, field)
            prev: dict[str, Any] | None = json.loads(prev_raw) if prev_raw else None
            if prev is not None and not a.anomalous:
                # Detectors have adapted to the fault; ask the frozen pre-onset baseline instead.
                ref = await load_reference(r, svc, w.template)
                a.anomalous = still_anomalous(
                    series[0]["points"],
                    datetime.fromisoformat(prev["since"]).timestamp(),
                    t.unit,
                    t.worse_when,
                    threshold=dc.threshold,
                    persistence=dc.persistence,
                    floor=w.floor,
                    saturation=t.saturation,
                    reference=ref,
                )
            if a.anomalous and prev is None and a.since is not None:
                if windows is None:
                    async with session_scope() as db:
                        windows = await disturbed_windows(db, svc, start, now)
                history: list[list[float]] = []
                if w.routine:
                    try:
                        res_h = await backend.fetch(
                            t,
                            t.render({"service": svc}),
                            {"service": svc},
                            now - ROUTINE_HISTORY,
                            now,
                            ROUTINE_STEP_S,
                        )
                        history = (res_h.get("series") or [{}])[0].get("points", [])
                    except TelemetryUnavailable as e:  # judge on the look-back alone
                        summary["errors"].append(f"{field}: routine history: {e}")
                if w.routine and not above_routine_level(
                    series[0]["points"], a.since, dc.persistence, saturation=t.saturation, history=history
                ):
                    log.info(
                        "sentinel.suppressed",
                        field=field,
                        value=a.value,
                        expected=a.expected,
                        reason="at the level the signal routinely held before the onset",
                    )
                    summary["suppressed"].append(field)
                    continue
                if not confirmed_against_undisturbed(
                    series[0]["points"],
                    a.since,
                    windows,
                    t.unit,
                    t.worse_when,
                    threshold=dc.threshold,
                    persistence=dc.persistence,
                    floor=w.floor,
                    saturation=t.saturation,
                    reference=await load_reference(r, svc, w.template),
                ):
                    log.info(
                        "sentinel.suppressed",
                        field=field,
                        value=a.value,
                        expected=a.expected,
                        reason="normal against the undisturbed baseline",
                    )
                    summary["suppressed"].append(field)
                    continue
            labels = {"signal": w.template, "detector": a.detector or "", "source": "sentinel"}
            if a.anomalous:
                since = datetime.fromtimestamp(a.since or now.timestamp(), UTC)
                if prev is None:
                    alert = AlertEvent(
                        source="sentinel",
                        alertname=w.alertname,
                        severity=w.severity,  # type: ignore[arg-type]
                        service=svc,
                        namespace=ns,
                        labels=labels,
                        annotations={
                            "summary": (
                                f"{svc} {w.template} {_fmt(a.value, t.unit)} vs expected "
                                f"{_fmt(a.expected, t.unit)} ({a.score:+.1f} robust sigma, {a.detector})"
                            ),
                            "description": "Raised by AEGIS Sentinel (statistical detectors, no LLM).",
                        },
                        starts_at=since,
                    )
                    key = await _raise(alert)
                    await r.hset(
                        STATE_KEY,
                        field,
                        json.dumps(
                            {"since": since.isoformat(), "incident": key, "last_seen": now.isoformat()}
                        ),
                    )
                    summary["anomalies"].append({"field": field, "incident": key, **a.__dict__})
                    await publish(
                        "sentinel.anomaly",
                        {"service": svc, "signal": w.template, "incident": key, "detector": a.detector},
                    )
                else:
                    prev["last_seen"] = now.isoformat()
                    await r.hset(STATE_KEY, field, json.dumps(prev))
            elif prev is not None:
                last_seen = datetime.fromisoformat(prev["last_seen"])
                if (now - last_seen).total_seconds() >= s.sentinel_resolve_after_s:
                    await _raise(
                        AlertEvent(
                            source="sentinel",
                            alertname=w.alertname,
                            status="resolved",
                            severity=w.severity,  # type: ignore[arg-type]
                            service=svc,
                            namespace=ns,
                            labels=labels | {"detector": ""},
                            starts_at=datetime.fromisoformat(prev["since"]),
                            ends_at=last_seen,
                        )
                    )
                    await r.hdel(STATE_KEY, field)
                    summary["resolved"].append(field)
    return summary


async def run_sentinel() -> None:
    configure_logging()
    s = get_settings()
    log.info("sentinel.started", interval_s=s.sentinel_interval_s, watches=[w.template for w in WATCHES])
    apply_champion(s)
    next_topology = 0.0
    while True:
        beat()
        t0 = asyncio.get_running_loop().time()
        if t0 >= next_topology:
            # The topology snapshot used for alert grouping; a failed refresh keeps the previous snapshot.
            next_topology = t0 + s.topology_refresh_s
            try:
                from aegis.db.session import session_scope
                from aegis.topology.service import refresh

                async with session_scope() as db:
                    await asyncio.wait_for(refresh(db), timeout=15)
            except Exception as e:
                log.warning("topology.refresh_failed", error=f"{type(e).__name__}: {e}"[:300])
        try:
            out = await asyncio.wait_for(run_cycle(), timeout=max(10, s.sentinel_interval_s * 3))
            log.info(
                "sentinel.cycle",
                services=out["services"],
                anomalies=len(out["anomalies"]),
                resolved=len(out["resolved"]),
                errors=out["errors"][:3],
            )
        except Exception as e:  # one bad cycle must not stop the watcher
            log.error("sentinel.cycle_failed", error=f"{type(e).__name__}: {e}"[:500])
        elapsed = asyncio.get_running_loop().time() - t0
        await asyncio.sleep(max(1.0, s.sentinel_interval_s - elapsed))
