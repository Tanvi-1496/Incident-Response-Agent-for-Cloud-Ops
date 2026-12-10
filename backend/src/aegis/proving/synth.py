"""Deterministic synthetic telemetry for a known fault, written as fixture files.

The generator is seeded, so a scenario produces byte-identical fixtures every time: evaluation runs are
reproducible and comparable. Timestamps are relative to the window end (the fixture backend re-anchors them).
Values are plausible for the Meridian demo system, not taken from any real production system.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from aegis.agents.context import FaultClass

STEP = 15


@dataclass(frozen=True)
class ScenarioSpec:
    name: str
    origin: str
    fault: FaultClass
    callers: tuple[str, ...] = ()
    onset_min_before_end: int = 10
    window_min: int = 45
    old_version: str = "1.8.1"
    new_version: str | None = None  # set for deployment_regression
    deploy_min_before_onset: float = 3.0
    error_message: str = "RuntimeError: request failed"
    seed: int = 7
    extra_services: tuple[str, ...] = field(default_factory=tuple)
    # Set to model a fix: from this many minutes before the window end, every signal is back at its baseline.
    recovered_min_before_end: float | None = None


def _times(spec: ScenarioSpec) -> list[int]:
    return list(range(-spec.window_min * 60, 1, STEP))


def _series(
    spec: ScenarioSpec,
    rng: random.Random,
    base: float,
    after: float,
    noise: float,
    *,
    ramp: float = 0.0,
    flap: bool = False,
) -> list[list[float]]:
    onset = -spec.onset_min_before_end * 60
    healed = -spec.recovered_min_before_end * 60 if spec.recovered_min_before_end is not None else 1e9
    pts = []
    for t in _times(spec):
        v = base
        if onset <= t < healed:
            v = after + ramp * (t - onset) / 60
            if flap:
                v = 0.0 if (t // STEP) % 3 == 0 else 1.0
        pts.append([float(t), max(0.0, v + rng.gauss(0, noise))])
    return pts


def _write(root: Path, template: str, service: str, payload: dict[str, Any]) -> None:
    d = root / template
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{service}.json").write_text(json.dumps({"rel": True, **payload}, indent=1), encoding="utf-8")


def write_fixtures(spec: ScenarioSpec, root: Path) -> list[dict[str, Any]]:
    """Write fixture files under ``root``. Returns change records (relative seconds) to load into the change log."""
    rng = random.Random(spec.seed)
    f, o = spec.fault, spec.origin
    services = [o, *spec.callers, *spec.extra_services]
    errorish = f in (
        "error_burst",
        "deployment_regression",
        "config_change",
        "dependency_failure",
        "crash_loop",
    )

    for svc in services:
        is_o, is_c = svc == o, svc in spec.callers

        def s(
            base: float, after: float, noise: float, *, ramp: float = 0.0, flap: bool = False, _svc: str = svc
        ) -> dict[str, Any]:
            pts = _series(spec, rng, base, after, noise, ramp=ramp, flap=flap)
            return {"type": "series", "series": [{"labels": {"service": _svc}, "points": pts}]}

        _write(root, "request_rate", svc, s(8.0, 8.0, 0.3))
        err_after = 0.32 if (is_o and errorish) else 0.11 if (is_c and errorish) else 0.002
        _write(root, "error_ratio", svc, s(0.002, err_after, 0.001))
        slow = is_o and f in ("latency_regression", "db_pool_exhaustion", "cpu_saturation")
        _write(root, "latency_p95", svc, s(0.09, 1.4 if slow else (0.35 if is_c and slow else 0.09), 0.005))
        _write(root, "cpu_usage", svc, s(0.05, 0.95 if is_o and f == "cpu_saturation" else 0.05, 0.004))
        _write(
            root, "memory_rss", svc, s(120e6, 120e6, 1e6, ramp=6e6 if is_o and f == "memory_leak" else 0.0)
        )
        _write(
            root, "db_pool_utilisation", svc, s(0.3, 1.0 if is_o and f == "db_pool_exhaustion" else 0.3, 0.01)
        )
        _write(root, "availability", svc, s(1.0, 1.0, 0.0, flap=is_o and f == "crash_loop"))
        peer = o if is_c else ("postgres" if f == "db_pool_exhaustion" else "psp-sim")
        up_after = 2.5 if (is_c and errorish) or (is_o and f == "dependency_failure") else 0.0
        _write(
            root,
            "upstream_errors",
            svc,
            {
                "type": "series",
                "series": [
                    {
                        "labels": {"service": svc, "peer": peer},
                        "points": _series(spec, rng, 0.0, up_after, 0.01),
                    }
                ],
            },
        )

        # Build versions: the origin switches version shortly before onset in a deployment regression.
        onset = -spec.onset_min_before_end * 60
        deploy_at = onset - int(spec.deploy_min_before_onset * 60)
        if is_o and f == "deployment_regression" and spec.new_version:
            old = [[float(t), 1.0] for t in _times(spec) if t < deploy_at]
            new = [[float(t), 1.0] for t in _times(spec) if t >= deploy_at]
            series = [
                {"labels": {"service": svc, "version": spec.old_version}, "points": old},
                {"labels": {"service": svc, "version": spec.new_version}, "points": new},
            ]
        else:
            series = [
                {
                    "labels": {"service": svc, "version": spec.old_version},
                    "points": [[float(t), 1.0] for t in _times(spec)],
                }
            ]
        _write(root, "build_info", svc, {"type": "series", "series": series})

        # Logs: the origin emits the fault's signature after onset; others stay quiet.
        lines = []
        if is_o:
            for t in _times(spec):
                if t >= onset:
                    for j in range(2):
                        lines.append(
                            {
                                "ts": float(t) + j,
                                "line": json.dumps(
                                    {
                                        "level": "ERROR",
                                        "service": svc,
                                        "msg": "request failed",
                                        "error": spec.error_message,
                                        "route": "/orders",
                                        "status": 500,
                                        "trace_id": f"{rng.getrandbits(64):016x}",
                                    }
                                ),
                            }
                        )
        elif is_c and errorish:
            for t in _times(spec):
                if t >= onset and (t // STEP) % 2 == 0:
                    lines.append(
                        {
                            "ts": float(t),
                            "line": json.dumps(
                                {
                                    "level": "ERROR",
                                    "service": svc,
                                    "msg": "upstream call failed",
                                    "error": f"HTTPStatusError: Server error '500 Internal Server Error' for url 'http://{o}:8080/'",
                                    "status": 502,
                                    "trace_id": f"{rng.getrandbits(64):016x}",
                                }
                            ),
                        }
                    )
        _write(root, "error_logs", svc, {"type": "logs", "lines": lines[-200:]})
        vol = 8.0 if is_o else (2.0 if is_c and errorish else 0.0)
        _write(
            root,
            "log_volume_by_level",
            svc,
            {
                "type": "series",
                "series": [{"labels": {"level": "ERROR"}, "points": _series(spec, rng, 0.0, vol, 0.05)}],
            },
        )
        traces = []
        if is_c and errorish:
            for i in range(5):
                traces.append(
                    {
                        "trace_id": f"{rng.getrandbits(64):016x}",
                        "root": f"GET /{svc}",
                        "duration_ms": 120.0 + i,
                        "services": sorted({svc, o}),
                        "error_spans": [{"service": o, "operation": "POST /orders", "status": 500}],
                    }
                )
        _write(root, "error_traces", svc, {"type": "traces", "traces": traces})

    changes: list[dict[str, Any]] = []
    onset = -spec.onset_min_before_end * 60
    if f == "deployment_regression" and spec.new_version:
        changes.append(
            {
                "rel_s": onset - spec.deploy_min_before_onset * 60,
                "kind": "deployment",
                "target": o,
                "revision": spec.new_version,
                "summary": f"Deployed {o} {spec.new_version}",
                "source": "proving-ground",
            }
        )
    if f == "config_change":  # the same build, a changed configuration (no new version in build_info)
        changes.append(
            {
                "rel_s": onset - spec.deploy_min_before_onset * 60,
                "kind": "config",
                "target": o,
                "revision": "config-rev-2",
                "summary": f"Configuration of {o} changed",
                "source": "proving-ground",
            }
        )
    return changes


def absolute_changes(changes: list[dict[str, Any]], window_end: datetime) -> list[dict[str, Any]]:
    return [
        {**{k: v for k, v in c.items() if k != "rel_s"}, "ts": window_end + timedelta(seconds=c["rel_s"])}
        for c in changes
    ]
