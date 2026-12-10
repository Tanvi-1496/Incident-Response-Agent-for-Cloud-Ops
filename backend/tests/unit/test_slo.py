"""SLO burn-rate forecaster: multi-window burn rates, levels, budget and exhaustion (pure)."""

from __future__ import annotations

import pytest

from aegis.slo.forecast import SLO, bad_fraction, burn_rates, evaluate, level

SLO_ = SLO("x", "gateway", 0.995, 30, "test")
NOW = 1_000_000_000.0
DAY = 86400


def _series(seconds: int, err: float, *, fast_tail_s: int = 0, fast_err: float = 0.0, rps: float = 2.0):
    ts = [NOW - s for s in range(seconds, -1, -60)]
    errors = [[t, fast_err if NOW - t < fast_tail_s else err] for t in ts]
    requests = [[t, rps] for t in ts]
    return errors, requests


def test_steady_small_error_rate_is_within_budget() -> None:
    e, r = _series(3 * DAY, 0.001)
    ev = evaluate(SLO_, e, r, NOW)
    assert ev.level == "ok" and ev.burn["1h"] == pytest.approx(0.2) and ev.burn["3d"] == pytest.approx(0.2)
    # 3 days at a fifth of the sustainable rate spend 0.2 * 3/30 = 2% of the period's budget.
    assert ev.budget_remaining == pytest.approx(0.98, abs=0.001)
    assert ev.exhaustion_s == pytest.approx(0.98 * 30 * DAY / 0.2, rel=0.01)


def test_slow_burn_is_a_ticket_with_a_forecast() -> None:
    e, r = _series(3 * DAY, 0.01)  # burn 2 for three days: nobody gets paged, the budget still drains
    ev = evaluate(SLO_, e, r, NOW)
    assert ev.level == "ticket" and ev.burn["3d"] == pytest.approx(2.0)
    assert ev.budget_remaining == pytest.approx(0.8, abs=0.001)
    assert ev.exhaustion_s == pytest.approx(0.8 * 30 * DAY / 2.0, rel=0.01)  # about 12 days


def test_fast_burn_pages() -> None:
    e, r = _series(3 * DAY, 0.0005, fast_tail_s=3600, fast_err=0.2)  # last hour at 20% errors: burn 40
    ev = evaluate(SLO_, e, r, NOW)
    assert ev.level == "page" and ev.burn["5m"] == pytest.approx(40.0) and ev.burn["1h"] > 14.4


def test_short_history_only_judges_the_windows_it_covers() -> None:
    e, r = _series(3 * 3600, 0.01)  # three hours of data
    burn = burn_rates(e, r, NOW, SLO_.budget)
    assert (
        burn["2h"] == pytest.approx(2.0) and burn["6h"] is None and burn["1d"] is None and burn["3d"] is None
    )
    assert level(burn) == "ok"  # every ticket rule needs a long window: no evidence, no alarm


def test_no_traffic_is_no_data_never_an_alert() -> None:
    e, r = _series(DAY, 0.5, rps=0.0)
    ev = evaluate(SLO_, e, r, NOW)
    assert ev.level == "no_data" and ev.budget_remaining is None and ev.exhaustion_s is None
    assert level({}) == "no_data"


def test_bad_fraction_is_traffic_weighted_and_skips_gaps() -> None:
    errors = [[0.0, 0.5], [60.0, 0.0], [120.0, 0.9]]
    requests = [[0.0, 1.0], [60.0, 3.0]]  # no request sample at 120: that error point is skipped
    frac, covered = bad_fraction(errors, requests, 0.0, 200.0)
    assert frac == pytest.approx(0.5 / 4) and covered == 120


def test_exhausted_budget_forecasts_zero() -> None:
    e, r = _series(3 * DAY, 0.06)  # burn 12 for three days: 1.2x the whole period's budget already spent
    ev = evaluate(SLO_, e, r, NOW)
    assert ev.budget_remaining is not None and ev.budget_remaining < 0 and ev.exhaustion_s == 0.0
