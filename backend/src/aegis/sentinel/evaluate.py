"""Detector evaluation: event-level precision, recall, F1, detection delay and false alarms.

Window-based scoring in the spirit of NAB (an alarm inside a labelled window counts once; alarms outside any
window are false positives) but **not** the official NAB score, which weights early detection with a sigmoid
and uses application profiles. The report says so.
"""

from __future__ import annotations

import statistics
import time
from dataclasses import dataclass
from typing import Any

import numpy as np

from aegis.core.logging import get_logger
from aegis.sentinel.datasets import LabelledSeries
from aegis.sentinel.detectors import (
    Detector,
    Drift,
    Ensemble,
    STLResidual,
    alarms,
    default_detectors,
    ensemble_for,
    seasonal_aware,
)

log = get_logger(__name__)
MERGE_GAP = 10  # alarms closer than this many points form one alarm event


@dataclass
class SeriesResult:
    tp_events: int
    fp_events: int
    windows: int
    detected: int
    delays: list[int]
    points: int


def alarm_events(flags: np.ndarray, gap: int = MERGE_GAP) -> list[tuple[int, int]]:
    events: list[tuple[int, int]] = []
    idx = np.flatnonzero(flags)
    for i in idx:
        if events and i - events[-1][1] <= gap:
            events[-1] = (events[-1][0], int(i))
        else:
            events.append((int(i), int(i)))
    return events


def score_series(s: LabelledSeries, flags: np.ndarray) -> SeriesResult:
    events = alarm_events(flags)
    tp = fp = 0
    for a, b in events:
        if any(a <= we and b >= ws for ws, we in s.windows):
            tp += 1
        else:
            fp += 1
    detected, delays = 0, []
    for k, (ws, we) in enumerate(s.windows):
        hits = np.flatnonzero(flags[ws : we + 1])
        if hits.size:
            detected += 1
            if s.onsets:
                delays.append(int(ws + hits[0] - s.onsets[k]))
    return SeriesResult(tp, fp, len(s.windows), detected, delays, len(s.values))


def _instantiate(det: Detector, s: LabelledSeries) -> Detector | None:
    """The detector as configured for this series (seasonal variants need the series' own period)."""
    if isinstance(det, STLResidual):
        return STLResidual(period=s.period, robust=det.robust) if s.period else None
    if isinstance(det, Ensemble):
        return ensemble_for(s.period)
    if isinstance(det, Drift):
        return seasonal_aware(det, s.period)
    return det


def run_one(det: Detector, s: LabelledSeries, threshold: float, persistence: int) -> dict[str, Any] | None:
    d = _instantiate(det, s)
    if d is None:
        return None
    t0 = time.perf_counter()
    score, expected = d.score(s.values)
    flags = alarms(s.values, score, expected, threshold, persistence, direction="either")
    r = score_series(s, flags)
    return {**r.__dict__, "seconds": time.perf_counter() - t0}


def aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    tp = sum(r["tp_events"] for r in rows)
    fp = sum(r["fp_events"] for r in rows)
    windows = sum(r["windows"] for r in rows)
    detected = sum(r["detected"] for r in rows)
    points = sum(r["points"] for r in rows)
    delays = [d for r in rows for d in r["delays"]]
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = detected / windows if windows else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "false_alarms_per_1k_points": round(1000 * fp / points, 3) if points else 0.0,
        "median_delay_points": statistics.median(delays) if delays else None,
        "windows": windows,
        "alarm_events": tp + fp,
        "points": points,
        "series_scored": len(rows),
        "seconds": round(sum(r["seconds"] for r in rows), 2),
    }


def _config_key(threshold: float, persistence: int) -> str:
    """Checkpoints are valid only for the same detector code and settings."""
    import hashlib
    from pathlib import Path

    import aegis.sentinel.detectors as mod

    code = hashlib.sha256(Path(mod.__file__).read_bytes()).hexdigest()[:12]
    return f"{code}:t={threshold}:p={persistence}"


def evaluate(
    datasets: dict[str, list[LabelledSeries]],
    threshold: float = 4.0,
    persistence: int = 2,
    *,
    detectors: list[Detector] | None = None,
    checkpoint: str | None = None,
    budget_s: float | None = None,
    progress: bool = False,
) -> dict[str, Any]:
    """Series-major evaluation: each series is scored by every detector before moving on, so the STL fit
    of a series is computed once and reused by every detector that deseasonalises it.

    ``checkpoint``: a JSONL file of per-(series, detector) results. Existing rows for the same detector code
    and settings are reused, new rows are appended as they finish, so an interrupted run resumes.
    ``budget_s``: stop starting new series after this many seconds; the report then says it is partial.
    """
    import json
    from pathlib import Path

    dets = detectors or default_detectors(period=1)  # period placeholder: STL uses each series' own
    key = _config_key(threshold, persistence)
    done: dict[tuple[str, str], dict[str, Any] | None] = {}
    ck = Path(checkpoint) if checkpoint else None
    if ck and ck.exists():
        for line in ck.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row.get("config") == key:
                done[(row["series"], row["detector"])] = row["result"]
    t_start = time.perf_counter()
    total = sum(len(v) for v in datasets.values())
    seen = 0
    stopped_early = False
    per: dict[str, dict[str, list[dict[str, Any]]]] = {ds: {d.name: [] for d in dets} for ds in datasets}
    for ds_name, series in datasets.items():
        for s in series:
            if budget_s is not None and time.perf_counter() - t_start > budget_s:
                stopped_early = True
                break
            seen += 1
            for det in dets:
                k = (s.name, det.name)
                if k not in done:
                    done[k] = run_one(det, s, threshold, persistence)
                    if ck:
                        with ck.open("a", encoding="utf-8") as f:
                            f.write(
                                json.dumps(
                                    {"config": key, "series": s.name, "detector": det.name, "result": done[k]}
                                )
                                + "\n"
                            )
                if done[k] is not None:
                    per[ds_name][det.name].append(done[k])  # type: ignore[arg-type]
            if progress:
                log.info(
                    "eval.progress",
                    series=s.name,
                    done=seen,
                    total=total,
                    elapsed_s=round(time.perf_counter() - t_start, 1),
                )
        if stopped_early:
            break
    out: dict[str, Any] = {
        "threshold": threshold,
        "persistence": persistence,
        "config": key,
        "complete": not stopped_early,
        "series_evaluated": seen,
        "series_total": total,
        "datasets": {},
    }
    for ds_name, series in datasets.items():
        out["datasets"][ds_name] = {
            "series": len(series),
            "detectors": {name: aggregate(rows) for name, rows in per[ds_name].items()},
        }
    return out


def stl_parity(series: list[LabelledSeries], threshold: float = 4.0, persistence: int = 2) -> dict[str, Any]:
    """Compare robust (original) and non-robust (current) STL on the same series: alarms and metrics."""
    rows: dict[str, list[dict[str, Any]]] = {"robust": [], "fast": []}
    agree = total = 0
    for s in series:
        if not s.period:
            continue
        flags = {}
        for label, robust in (("robust", True), ("fast", False)):
            t0 = time.perf_counter()
            d = STLResidual(period=s.period, robust=robust)
            score, expected = d.score(s.values)
            flags[label] = alarms(s.values, score, expected, threshold, persistence, direction="either")
            rows[label].append(
                {**score_series(s, flags[label]).__dict__, "seconds": time.perf_counter() - t0}
            )
        agree += int((flags["robust"] == flags["fast"]).sum())
        total += len(s.values)
    return {
        "series": len(rows["fast"]),
        "point_agreement": round(agree / total, 5) if total else None,
        "robust": aggregate(rows["robust"]),
        "fast": aggregate(rows["fast"]),
    }


def log_to_mlflow(result: dict[str, Any], experiment: str = "aegis-sentinel") -> str | None:
    """Log each (dataset, detector) as an MLflow run when a tracking server is configured."""
    import os

    if not os.environ.get("MLFLOW_TRACKING_URI"):
        return None
    try:
        import mlflow

        mlflow.set_experiment(experiment)
        for ds, r in result["datasets"].items():
            for det, m in r["detectors"].items():
                with mlflow.start_run(run_name=f"{det}@{ds}"):
                    mlflow.log_params(
                        {
                            "detector": det,
                            "dataset": ds,
                            "threshold": result["threshold"],
                            "persistence": result["persistence"],
                        }
                    )
                    mlflow.log_metrics({k: float(v) for k, v in m.items() if isinstance(v, int | float)})
        return str(mlflow.get_tracking_uri())
    except Exception as e:  # tracking server down: the evaluation itself still stands
        log.warning("sentinel.mlflow_unavailable", error=f"{type(e).__name__}: {e}"[:300])
        return None


def to_markdown(result: dict[str, Any]) -> str:
    lines = [f"Threshold {result['threshold']} robust sigma, persistence {result['persistence']} points.", ""]
    if not result.get("complete", True):
        lines += [
            f"**Partial run:** {result['series_evaluated']} of {result['series_total']} series evaluated "
            "before the time budget ran out. Re-run with the same --checkpoint to resume.",
            "",
        ]
    for ds, r in result["datasets"].items():
        lines += [
            f"**{ds}** ({r['series']} series)",
            "",
            "| Detector | Series | Precision | Recall | F1 | False alarms / 1k pts | Median delay (pts) | Time (s) |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for det, m in r["detectors"].items():
            delay = "—" if m["median_delay_points"] is None else f"{m['median_delay_points']:g}"
            lines.append(
                f"| {det} | {m['series_scored']} | {m['precision']:.3f} | {m['recall']:.3f} | {m['f1']:.3f} | "
                f"{m['false_alarms_per_1k_points']:.2f} | {delay} | {m['seconds']:.1f} |"
            )
        lines.append("")
    return "\n".join(lines)
