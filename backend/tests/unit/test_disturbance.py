"""Baselines exclude windows disturbed by earlier incidents (fault, remediation, recovery).

Regression for a live false positive (INC-0021): after a remediation restart emptied the inventory pool, the
Sentinel expected 43 % and called the normal 80 % an anomaly.
"""

from __future__ import annotations

from aegis.remediation.verify import judge
from aegis.sentinel.service import assess, confirmed_against_undisturbed
from aegis.telemetry.disturbance import merge, undisturbed

STEP = 15.0


def _series(values: list[float], t0: float = 1_000_000.0) -> list[list[float]]:
    return [[t0 + i * STEP, v] for i, v in enumerate(values)]


# 90 min at 15 s: 30 min steady at 0.8, a 10 min fault at 1.0, the restart to 0 and a 12 min refill, then
# steady 0.8 again for the remaining ~37 min (the live shape around INC-0019 → INC-0021).
STEADY_A = [0.8] * 120
FAULT = [1.0] * 40
REFILL = [0.0] * 16 + [0.4] * 16 + [0.6] * 16
STEADY_B = [0.8] * 150
LIVE = _series(STEADY_A + FAULT + REFILL + STEADY_B)
T_FAULT = LIVE[120][0]
T_SETTLED = LIVE[120 + 40 + 48][0]
WINDOW = [(T_FAULT - 600.0, T_SETTLED + 60.0)]


def test_undisturbed_and_merge() -> None:
    pts = _series([1, 2, 3, 4, 5])
    t = [p[0] for p in pts]
    assert [v for _, v in undisturbed(pts, [(t[1], t[3])])] == [1, 4, 5]
    assert merge([(5, 9), (1, 3), (2, 4), (10, 11)]) == [(1, 4), (5, 9), (10, 11)]


def test_sentinel_confirmation_rejects_a_post_restart_artefact() -> None:
    since = LIVE[-8][0]
    kwargs = {"threshold": 4.0, "persistence": 3, "floor": 0.25}
    # Without the windows, the pre-onset band includes the dip and the refill; with them, 0.8 is normal.
    assert confirmed_against_undisturbed(LIVE, since, [], "ratio", "higher", **kwargs)
    assert not confirmed_against_undisturbed(LIVE, since, WINDOW, "ratio", "higher", **kwargs)


def test_sentinel_confirmation_keeps_a_real_fault_after_an_earlier_incident() -> None:
    real = _series(STEADY_A + FAULT + REFILL + [0.8] * 120 + [1.0] * 30)
    since = real[-30][0]
    a = assess(real, "ratio", "higher", threshold=4.0, persistence=3, drift=True, floor=0.25)
    assert a.anomalous
    kwargs = {"threshold": 4.0, "persistence": 3, "floor": 0.25}
    # 0.8 -> 1.0 is one connection of five, under the practical floor: only the saturation guard keeps a
    # full pool from being suppressed once the baseline is clean.
    assert not confirmed_against_undisturbed(real, since, WINDOW, "ratio", "higher", **kwargs)
    assert confirmed_against_undisturbed(real, since, WINDOW, "ratio", "higher", saturation=0.99, **kwargs)
    # The post-restart artefact is still rejected with the guard on (0.8 is not at capacity).
    assert not confirmed_against_undisturbed(
        LIVE, LIVE[-8][0], WINDOW, "ratio", "higher", saturation=0.99, **kwargs
    )


def test_confirmation_without_undisturbed_history_lets_the_detection_stand() -> None:
    pts = _series([0.0] * 40 + [0.8] * 10)
    everything = [(pts[0][0] - 1, pts[-1][0] + 1)]
    assert confirmed_against_undisturbed(
        pts, pts[-5][0], everything, "ratio", "higher", threshold=4.0, persistence=3, floor=0.25
    )


def test_recovery_baseline_skips_an_earlier_incident() -> None:
    # The new incident starts after the refill; its pre-incident baseline must not include the dip.
    pts = _series(STEADY_A + FAULT + REFILL + [0.8] * 40 + [1.0] * 20 + [0.8] * 20)
    baseline_end = pts[-40][0]
    settle_from = pts[-16][0]
    # Recovery back to 0.8 with a polluted baseline still "recovers", but the band is wide and meaningless...
    _status_raw, raw = judge(pts, baseline_end, settle_from, "ratio", "higher", 4.0, 0.25, 1.0)
    status, d = judge(pts, baseline_end, settle_from, "ratio", "higher", 4.0, 0.25, 1.0, WINDOW)
    assert status == "recovered"
    assert d["baseline"] == 0.8 and d["excluded_points"] > 0
    assert raw["band"] >= d["band"]
    # ...and a recovery to only 0.4 (pool half-drained) must not pass against the clean baseline.
    bad = _series(STEADY_A + FAULT + REFILL + [0.8] * 40 + [1.0] * 20 + [0.4] * 20)
    assert (
        judge(bad, baseline_end, settle_from, "ratio", "lower", 4.0, 0.25, None, WINDOW)[0]
        == "still_degraded"
    )


def test_reference_summary_needs_enough_undisturbed_points() -> None:
    from aegis.telemetry.reference import MIN_POINTS, summarise

    assert summarise(_series([0.8] * (MIN_POINTS - 1))) is None
    ref = summarise(_series([0.8] * 100 + [0.6] * 20))
    assert ref is not None and ref.median == 0.8 and ref.n == 120
    assert "undisturbed points" in ref.describe()


def test_back_to_back_incidents_verify_against_the_stored_reference() -> None:
    """Live (INC-0023): incidents since 16:06 left no undisturbed point, and every verdict was insufficient."""
    from aegis.telemetry.reference import summarise

    ref = summarise(_series([0.8] * 200))
    assert ref is not None
    pts = _series(FAULT + REFILL + [1.0] * 20 + [0.8] * 20)
    everything = [(pts[0][0] - 1, pts[-20][0])]  # all history before recovery is disturbed
    baseline_end, settle_from = pts[-40][0], pts[-16][0]
    args = (pts, baseline_end, settle_from, "ratio", "higher", 4.0, 0.25, 1.0, everything)
    assert judge(*args)[0] == "insufficient_data"
    status, d = judge(*args, ref)
    assert status == "recovered" and d["baseline"] == 0.8 and "reference baseline" in d["baseline_source"]
    # Still saturated: the reference does not let a full pool pass.
    stuck = _series(FAULT + REFILL + [1.0] * 40)
    assert (
        judge(stuck, baseline_end, settle_from, "ratio", "higher", 4.0, 0.25, 1.0, everything, ref)[0]
        == "still_degraded"
    )


def test_sentinel_confirmation_uses_the_reference_without_undisturbed_history() -> None:
    from aegis.telemetry.reference import summarise

    ref = summarise(_series([0.8] * 200))
    pts = _series([0.0] * 40 + [0.8] * 10)  # post-restart refill; all of it disturbed
    everything = [(pts[0][0] - 1, pts[-5][0])]
    kwargs = {"threshold": 4.0, "persistence": 3, "floor": 0.25, "saturation": 0.99}
    assert confirmed_against_undisturbed(
        pts, pts[-5][0], everything, "ratio", "higher", **kwargs
    )  # fail-open
    assert not confirmed_against_undisturbed(
        pts, pts[-5][0], everything, "ratio", "higher", reference=ref, **kwargs
    )
