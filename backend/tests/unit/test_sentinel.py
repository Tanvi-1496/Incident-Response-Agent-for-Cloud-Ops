"""Sentinel detectors and assessment: causal, practically significant, and quiet on noise."""

from __future__ import annotations

import numpy as np
import pytest

from aegis.sentinel.datasets import synthetic
from aegis.sentinel.detectors import (
    EWMA,
    ChangePoint,
    Drift,
    IsolationForestDetector,
    RobustZ,
    STLResidual,
    alarms,
    ensemble_for,
)
from aegis.sentinel.evaluate import alarm_events, evaluate, score_series
from aegis.sentinel.service import WATCHES, above_routine_level, assess, still_anomalous


def _noise(n: int = 400, seed: int = 1, level: float = 100.0, sd: float = 2.0) -> np.ndarray:
    return level + np.random.default_rng(seed).normal(0, sd, n)


@pytest.mark.parametrize("det", [RobustZ(), EWMA(), ChangePoint(), Drift(), IsolationForestDetector()])
def test_detectors_are_causal(det: object) -> None:
    """Changing the future must not change any past score."""
    x = _noise()
    y = x.copy()
    y[300:] += 50
    sx, _ = det.score(x)  # type: ignore[attr-defined]
    sy, _ = det.score(y)  # type: ignore[attr-defined]
    np.testing.assert_allclose(np.nan_to_num(sx[:300]), np.nan_to_num(sy[:300]))


@pytest.mark.parametrize("det", [RobustZ(), EWMA(), ChangePoint()])
def test_level_shift_is_detected_quickly(det: object) -> None:
    x = _noise()
    x[250:] += 30  # 15 sigma
    score, exp = det.score(x)  # type: ignore[attr-defined]
    flags = alarms(x, score, exp, threshold=4.0, persistence=2)
    first = int(np.flatnonzero(flags)[0])
    assert 250 <= first <= 260
    assert not flags[:250].any()


def test_drift_catches_a_slow_leak_that_level_detectors_miss() -> None:
    x = _noise(600)
    x[300:] += np.linspace(0, 40, 300)  # 20 sigma over 300 points: ~0.13 sigma per step
    for det in (RobustZ(), EWMA()):
        s, e = det.score(x)
        assert not alarms(x, s, e, 4.0, 2).any(), det.name
    s, e = Drift().score(x)
    flags = alarms(x, s, e, 4.0, 2)
    assert flags.any() and int(np.flatnonzero(flags)[0]) > 300


def test_abs_floor_suppresses_statistically_surprising_but_tiny_moves() -> None:
    x = np.full(300, 0.001) + np.random.default_rng(3).normal(0, 0.0001, 300)
    x[200:] += 0.002  # 20 sigma, but 0.2 percentage points of error rate
    s, e = RobustZ().score(x)
    assert alarms(x, s, e, 4.0, 2).any()
    assert not alarms(x, s, e, 4.0, 2, abs_floor=0.01).any()


def test_stl_handles_seasonality_and_ensemble_uses_it() -> None:
    n, p = 1200, 120
    t = np.arange(n)
    x = 100 + 20 * np.sin(2 * np.pi * t / p) + np.random.default_rng(5).normal(0, 1, n)
    s, e = STLResidual(period=p).score(x)
    assert not alarms(x, s, e, 4.0, 3, direction="either").any()
    x[900:] += 15
    s, e = ensemble_for(p).score(x)
    flags = alarms(x, s, e, 4.0, 2, direction="either")
    assert flags[900:920].any() and not flags[:900].any()


def test_alarm_events_merge_nearby_alarms_and_scoring_counts_once() -> None:
    flags = np.zeros(100, dtype=bool)
    flags[[10, 12, 15, 60]] = True
    assert alarm_events(flags) == [(10, 15), (60, 60)]
    s = synthetic(per_kind=1)[0]
    f = np.zeros(len(s.values), dtype=bool)
    ws, _ = s.windows[0]
    f[ws + 2] = True
    r = score_series(s, f)
    assert (r.tp_events, r.fp_events, r.detected) == (1, 0, 1)


def test_synthetic_dataset_is_reproducible_and_labelled() -> None:
    a, b = synthetic(seed=9, per_kind=2), synthetic(seed=9, per_kind=2)
    assert [s.name for s in a] == [s.name for s in b]
    assert all(np.array_equal(x.values, y.values) for x, y in zip(a, b, strict=True))
    assert all(s.windows for s in a if s.kind != "clean")
    assert all(not s.windows for s in a if s.kind == "clean")


def test_evaluation_reports_every_detector() -> None:
    r = evaluate({"synthetic": synthetic(per_kind=1)})
    dets = r["datasets"]["synthetic"]["detectors"]
    assert {"robust_z", "ewma", "changepoint", "drift", "isolation_forest", "ensemble", "stl"} <= set(dets)
    assert all(0 <= m["precision"] <= 1 and 0 <= m["recall"] <= 1 for m in dets.values())


def test_assess_reports_onset_and_the_frozen_baseline_keeps_it_open() -> None:
    x = _noise(320, level=0.01, sd=0.001)
    x[200:280] = 0.2  # error ratio jumps to 20% for 80 points (20 minutes at 15 s), then recovers
    pts = [[1000.0 + 15 * i, float(v)] for i, v in enumerate(x)]
    assert not assess(pts[:200], "ratio", "higher", threshold=4.0, persistence=3).anomalous
    a = assess(pts[:204], "ratio", "higher", threshold=4.0, persistence=3)
    assert a.anomalous and a.detector == "ensemble"
    assert a.since == pts[200][0]
    # 20 minutes in, the adaptive detectors have absorbed the fault...
    assert not assess(pts[:279], "ratio", "higher", threshold=4.0, persistence=3).anomalous
    # ...but against the pre-onset baseline it is plainly still happening, and over once it recovers.
    assert still_anomalous(pts[:279], a.since, "ratio", "higher", threshold=4.0, persistence=3)
    assert not still_anomalous(pts, a.since, "ratio", "higher", threshold=4.0, persistence=3)


def test_assess_needs_enough_history() -> None:
    assert not assess([[0.0, 1.0]] * 10, "ratio", "higher", threshold=4.0, persistence=2).anomalous


def test_a_draining_pool_is_not_a_leak_regression_live_2026_12_09() -> None:
    """Live false alarm: quantised pool steps (0.6 -> 0.8) then a drop to 0.2 alarmed as 'drift up'."""
    rng = np.random.default_rng(2)
    vals = [0.8] * 120 + [0.6] * 5 + [0.8] * 20 + [0.2] * 3
    vals = [v if rng.random() > 0.02 else 0.6 for v in vals]
    pts = [[1000.0 + 60 * i, v] for i, v in enumerate(vals)]
    assert not assess(pts, "ratio", "higher", threshold=4.0, persistence=3, drift=True, floor=0.25).anomalous
    # The same check without the direction fix would have needed only |deviation| >= floor.
    x = np.array(vals)
    s, e = Drift().score(x)
    assert not alarms(x, s, e, 4.0, 1, "higher", abs_floor=0.01)[-3:].any()


def test_a_filling_pool_still_alarms_with_the_pool_floor() -> None:
    vals = [0.4] * 150 + [1.0] * 6
    pts = [[1000.0 + 15 * i, v] for i, v in enumerate(vals)]
    a = assess(pts, "ratio", "higher", threshold=4.0, persistence=3, drift=True, floor=0.25)
    assert a.anomalous


def test_evaluation_checkpoint_resumes_and_budget_marks_partial(tmp_path: object) -> None:
    from pathlib import Path

    ck = Path(str(tmp_path)) / "ck.jsonl"
    data = {"synthetic": synthetic(per_kind=1)}
    dets = [RobustZ(), EWMA()]
    partial = evaluate(data, detectors=dets, checkpoint=str(ck), budget_s=0.0)
    assert partial["complete"] is False and partial["series_evaluated"] == 0
    full = evaluate(data, detectors=dets, checkpoint=str(ck))
    assert full["complete"] and full["series_evaluated"] == 5
    rows = ck.read_text().splitlines()
    assert len(rows) == 10  # 5 series x 2 detectors
    again = evaluate(data, detectors=dets, checkpoint=str(ck))  # everything served from the checkpoint
    assert len(ck.read_text().splitlines()) == 10
    assert again["datasets"] == full["datasets"]


def test_fast_and_robust_stl_agree_on_seasonal_series() -> None:
    from aegis.sentinel.evaluate import stl_parity

    seasonal = [s for s in synthetic(per_kind=2) if s.period]
    r = stl_parity(seasonal)
    assert r["series"] == len(seasonal) and r["point_agreement"] >= 0.95
    assert r["fast"]["recall"] >= r["robust"]["recall"] - 0.1


def _pts(vals: list[float], step: float = 15.0) -> list[list[float]]:
    return [[1000.0 + step * i, v] for i, v in enumerate(vals)]


def test_a_pool_refilling_to_its_routine_level_is_not_an_alarm_regression_2026_12_09() -> None:
    """Replayed live false alarms (INC-0013/0024): orders holds 4 of 5 connections; a restart empties the pool
    for ten minutes and the refill back to 80% looked like a step up to the drift detector."""
    # The stored orders series for the 90 minutes before the 18:46 alarm, run-length encoded at a 15 s step,
    # with the 255 s scrape gap while the stack restarted.
    runs = [
        (0.8, 127),
        (0.6, 20),
        (0.8, 27),
        (0.4, 20),
        (0.8, 34),
        (0.6, 30),
        (0.0, 42),
        (0.8, 4),
        (0.4, 20),
        (0.8, 21),
    ]
    pts: list[list[float]] = []
    t = 1000.0
    for value, n in runs:
        for _ in range(n):
            pts.append([t, value])
            t += 255.0 if (value == 0.0 and len(pts) == 300) else 15.0
    a = assess(pts, "ratio", "higher", threshold=4.0, persistence=3, drift=True, floor=0.25)
    assert a.anomalous and a.since is not None  # the detectors alone do raise it
    assert not above_routine_level(pts, a.since, 3, saturation=0.99)
    pool = next(w for w in WATCHES if w.template == "db_pool_utilisation")
    assert pool.routine


def test_routine_level_guard_keeps_real_pool_faults() -> None:
    leak = _pts([0.4] * 240 + [0.8] * 6)  # a leak above the everyday 40%
    assert above_routine_level(leak, leak[240][0], 3, saturation=0.99)
    full = _pts([1.0] * 200 + [0.4] * 40 + [1.0] * 6)  # saturated counts even if it was saturated before
    assert above_routine_level(full, full[240][0], 3, saturation=0.99)
    short = _pts([0.8] * 10 + [0.8] * 3)  # too little history to judge: the detection stands
    assert above_routine_level(short, short[10][0], 3, saturation=0.99)


def test_after_a_cold_start_the_routine_level_comes_from_the_longer_history_regression_2026_12_10() -> None:
    """Live false alarm INC-0027: the stack cold-started at 06:57, orders warmed from 40% to its everyday 80%,
    and the 90-minute look-back held only the warm-up, so 80% was above its median. Stored series at 07:31:15."""
    runs = [
        (0.4, 55),
        (0.0, 20),
        (0.6, 1),
        (0.8, 1),
        (0.6, 8),
        (0.8, 1),
        (0.6, 19),
        (0.8, 4),
        (1.0, 1),
        (0.8, 14),
    ]
    t0 = 100_000.0
    pts = _pts([v for v, n in runs for _ in range(n)])
    pts = [[t0 + p[0], p[1]] for p in pts]
    a = assess(pts, "ratio", "higher", threshold=4.0, persistence=3, drift=True, floor=0.25)
    assert a.anomalous and a.detector == "drift" and a.since is not None
    assert above_routine_level(pts, a.since, 3, saturation=0.99)  # the look-back alone let it through
    # The day before, at a 5-minute step: orders held 80%.
    history = [[t0 - 300.0 * i, 0.8] for i in range(1, 72)]
    assert not above_routine_level(pts, a.since, 3, saturation=0.99, history=history)
    # A real step above the everyday level still counts, and so does saturation.
    leak = [[t, 1.0] for t, _ in pts[-3:]]
    assert above_routine_level(pts[:-3] + leak, a.since, 3, saturation=0.99, history=history)
