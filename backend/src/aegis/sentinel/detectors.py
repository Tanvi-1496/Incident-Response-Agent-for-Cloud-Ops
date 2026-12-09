"""Anomaly detectors for single metric series.

Every detector is **causal**: the score at point *i* uses only points before *i*, so offline evaluation measures
what the online service would have seen. Scores are in "robust sigma" units (how many robust standard deviations
the point sits from what the detector expected) so one threshold means roughly the same thing for each detector.

Alarms need ``persistence`` consecutive points over the threshold *and* a practically significant deviation
(``abs_floor``, in the series' own units): a statistically surprising move of 0.1% error rate is not an incident.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Literal, Protocol

import numpy as np
import pandas as pd

Direction = Literal["higher", "lower", "either"]
MAD_TO_SIGMA = 1.4826


class Detector(Protocol):
    name: str

    def score(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Return (signed score in robust-sigma units, expected value), NaN during warm-up."""
        ...


def _sigma_floor(x: np.ndarray) -> float:
    """A tiny scale floor so a perfectly flat baseline does not turn any change into an infinite score."""
    finite = x[np.isfinite(x)]
    return max(1e-9, 0.01 * float(np.median(np.abs(finite))) if finite.size else 1e-9)


@dataclass
class RobustZ:
    """Distance from the trailing median, scaled by the trailing MAD."""

    window: int = 60
    name: str = "robust_z"

    def score(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        s = pd.Series(x).shift(1)
        med = s.rolling(self.window, min_periods=self.window // 2).median()
        mad = (s - med).abs().rolling(self.window, min_periods=self.window // 2).median() * MAD_TO_SIGMA
        scale = np.maximum(mad.to_numpy(), _sigma_floor(x))
        return (x - med.to_numpy()) / scale, med.to_numpy()


@dataclass
class EWMA:
    """Exponentially weighted mean and variance (a control chart); adapts to slow drift, flags fast moves."""

    alpha: float = 0.05
    warmup: int = 30
    name: str = "ewma"

    def score(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        n = len(x)
        out, exp = np.full(n, np.nan), np.full(n, np.nan)
        floor = _sigma_floor(x)
        mean, var, seen = math.nan, 0.0, 0
        for i in range(n):
            v = x[i]
            if not math.isfinite(v):
                continue
            if seen >= self.warmup:
                sd = max(math.sqrt(var), floor)
                out[i] = (v - mean) / sd
                exp[i] = mean
            if seen == 0:
                mean = v
            else:
                d = v - mean
                # An alarmed point is down-weighted so a sustained fault does not instantly become the baseline.
                a = self.alpha * (0.1 if seen >= self.warmup and abs(out[i]) > 4 else 1.0)
                mean += a * d
                var = (1 - a) * (var + a * d * d)
            seen += 1
        return out, exp


_STL_CACHE: dict[tuple[str, int, bool], tuple[np.ndarray, np.ndarray, np.ndarray]] = {}


@dataclass
class STLResidual:
    """Seasonal-trend decomposition (STL) fitted on history, refitted once per period; scores the residual.

    Needs a known ``period`` (in points) and four periods of history before it scores anything. Without seasonality it adds
    nothing over RobustZ, so the service uses it only for series that declare a period.
    """

    period: int = 288
    name: str = "stl"
    # Robust STL (15 outer iterations) was the original; non-robust gives the same verdicts at a fraction of
    # the cost because robustness already comes from the phase-wise medians. Verified by `aegis eval anomaly
    # --stl-parity` (see docs/evaluation/anomaly-detection.md).
    robust: bool = False

    def _fit(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Causal (level, seasonal profile, noise sd) per point; NaN for the first four periods.

        Cached on the series' bytes: an ensemble deseasonalises the same series once per member.
        """
        import hashlib

        key = (
            hashlib.blake2b(np.ascontiguousarray(x).tobytes(), digest_size=16).hexdigest(),
            self.period,
            self.robust,
        )
        hit = _STL_CACHE.get(key)
        if hit is None:
            hit = self._fit_uncached(x)
            if len(_STL_CACHE) >= 8:  # evaluation is series-major, so a handful of entries is enough
                _STL_CACHE.pop(next(iter(_STL_CACHE)))
            _STL_CACHE[key] = hit
        return hit

    def _fit_uncached(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        from statsmodels.tsa.seasonal import STL

        n, p = len(x), self.period
        level, season, sd = np.full(n, np.nan), np.full(n, np.nan), np.full(n, np.nan)
        floor = _sigma_floor(x)
        for b in range(4 * p, n, p):
            hist = pd.Series(x[:b]).interpolate(limit_direction="both").to_numpy()[-5 * p :]
            trend = np.asarray(STL(hist, period=p, robust=self.robust).fit().trend)
            detrended = (hist - trend).reshape(-1, p)  # one row per period, aligned on phase
            # Seasonal profile: phase-wise median of the last three periods (robust to one bad day).
            profile = np.median(detrended[-3:], axis=0)
            # Noise scale out of sample: predict the newest period from the three before it.
            held_out = detrended[-1] - np.median(detrended[-4:-1], axis=0)
            end = min(b + p, n)
            level[b:end] = float(trend[-1])
            season[b:end] = profile[: end - b]
            sd[b:end] = max(float(np.median(np.abs(held_out - np.median(held_out)))) * MAD_TO_SIGMA, floor)
        return level, season, sd

    def seasonal(self, x: np.ndarray) -> np.ndarray:
        return self._fit(x)[1]

    def score(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        level, season, sd = self._fit(x)
        expected = level + season
        return (x - expected) / sd, expected


@dataclass
class ChangePoint:
    """Mean change-point scan (single-change GLR / CUSUM) over a trailing window, rerun every ``stride`` points.

    For every split of the window it computes the two-sample statistic |mean(after) - mean(before)| / sigma *
    sqrt(k (n - k) / n) with cumulative sums, so one scan is O(window). A change is accepted when the best
    statistic exceeds ``min_stat`` and the change happened within the last ``recent`` points; the point then
    scores the shift in robust sigma of the pre-change segment.

    ruptures' PELT did the same job ~60x slower in our measurement (196 s vs ~3 s on the synthetic set), which
    rules it out for the online service; it remains a dependency for offline analysis.
    """

    window: int = 120
    stride: int = 5
    recent: int = 30
    min_size: int = 5
    min_stat: float = 6.0
    name: str = "changepoint"

    def score(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        n = len(x)
        out, exp = np.full(n, np.nan), np.full(n, np.nan)
        clean = pd.Series(x).interpolate(limit_direction="both").to_numpy()
        floor = _sigma_floor(x)
        w, m = self.window, self.min_size
        k = np.arange(m, w - m + 1)
        current = (0.0, math.nan)
        for i in range(w, n):
            if (i - w) % self.stride == 0:
                seg = clean[i - w : i]
                sd = max(float(np.median(np.abs(np.diff(seg)))) * MAD_TO_SIGMA / math.sqrt(2), floor)
                cs = np.cumsum(seg)
                before = cs[k - 1] / k
                after = (cs[-1] - cs[k - 1]) / (w - k)
                stat = np.abs(after - before) / sd * np.sqrt(k * (w - k) / w)
                j = int(np.argmax(stat))
                split = int(k[j])
                current = (0.0, float(np.median(seg)))
                if stat[j] >= self.min_stat and w - split <= self.recent:
                    pre = seg[:split]
                    pre_sd = max(float(np.median(np.abs(pre - np.median(pre)))) * MAD_TO_SIGMA, sd)
                    current = (
                        (float(np.median(seg[split:])) - float(np.median(pre))) / pre_sd,
                        float(np.median(pre)),
                    )
            out[i], exp[i] = current
        return out, exp


@dataclass
class Drift:
    """Slow, steady growth: the least-squares slope over a trailing window, as total drift in noise sigma.

    Level detectors with adaptive baselines follow a slow ramp and never alarm, yet a ramp is exactly what a
    memory or connection leak looks like. The noise scale comes from first differences, so the slope itself
    does not inflate it.
    """

    window: int = 120
    name: str = "drift"

    def score(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        s = pd.Series(x).interpolate(limit_direction="both").shift(1)
        t = pd.Series(np.arange(len(x), dtype=float))
        w = self.window
        slope = s.rolling(w, min_periods=w).cov(t) / t.rolling(w, min_periods=w).var()
        noise = s.diff().abs().rolling(w, min_periods=w).median() * MAD_TO_SIGMA / math.sqrt(2)
        noise = np.maximum(noise.to_numpy(), _sigma_floor(x))
        start_level = s.rolling(w, min_periods=w).mean().to_numpy() - slope.to_numpy() * (w - 1) / 2
        return slope.to_numpy() * w / noise, start_level


@dataclass
class IsolationForestDetector:
    """Isolation Forest over short-window features, trained on the first ``train_frac`` of the series.

    Features: the value, its first difference, and its deviation from the trailing 10- and 30-point means.
    The score is mapped to sigma-like units with the training scores' median and MAD, so the same threshold
    applies. Unlike the other detectors it learns what "normal" looks like once, then stays fixed.
    """

    train_frac: float = 0.15
    seed: int = 7
    name: str = "isolation_forest"

    def score(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        from sklearn.ensemble import IsolationForest

        s = pd.Series(x).interpolate(limit_direction="both")
        prev = s.shift(1)
        feats = pd.DataFrame(
            {
                "v": s,
                "d": s.diff(),
                "m10": s - prev.rolling(10, min_periods=3).mean(),
                "m30": s - prev.rolling(30, min_periods=5).mean(),
            }
        )
        valid = feats.notna().all(axis=1).to_numpy()
        n = len(x)
        out, exp = np.full(n, np.nan), np.full(n, np.nan)
        train_end = max(int(n * self.train_frac), 50)
        tr = feats[valid & (np.arange(n) < train_end)]
        if len(tr) < 30:
            return out, exp
        model = IsolationForest(n_estimators=100, random_state=self.seed).fit(tr.to_numpy())
        tr_scores = -model.score_samples(tr.to_numpy())
        med = float(np.median(tr_scores))
        mad = max(float(np.median(np.abs(tr_scores - med))) * MAD_TO_SIGMA, 1e-6)
        idx = np.where(valid & (np.arange(n) >= train_end))[0]
        if idx.size:
            sc = (-model.score_samples(feats.iloc[idx].to_numpy()) - med) / mad
            # Isolation Forest is direction-blind; borrow the sign from the deviation against the trailing mean.
            out[idx] = sc * np.sign(feats["m30"].iloc[idx].to_numpy() + 1e-12)
        exp[:] = prev.rolling(30, min_periods=5).mean().to_numpy()
        return out, exp


@dataclass
class Deseasonalised:
    """Run a non-seasonal detector on the series minus its causal STL seasonal profile."""

    inner: Detector
    period: int
    name: str = ""

    def __post_init__(self) -> None:
        self.name = self.inner.name

    def score(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        season = STLResidual(period=self.period).seasonal(x)
        sc, exp = self.inner.score(x - np.nan_to_num(season, nan=0.0))
        warm = np.isnan(season)
        sc[warm] = np.nan
        return sc, exp + np.nan_to_num(season, nan=0.0)


@dataclass
class Ensemble:
    """Majority vote: a point is anomalous when at least ``min_votes`` members alarm on it."""

    members: list[Detector] = field(default_factory=lambda: [RobustZ(), EWMA(), ChangePoint()])
    min_votes: int = 2
    threshold: float = 4.0
    name: str = "ensemble"

    def score(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        scores = [d.score(x) for d in self.members]
        stack = np.vstack([s for s, _ in scores])
        # The ensemble's score is the min_votes-th largest magnitude, signed by the majority direction:
        # it crosses the threshold exactly when min_votes members do.
        mags = np.sort(np.nan_to_num(np.abs(stack), nan=0.0), axis=0)[::-1]
        kth = mags[self.min_votes - 1]
        sign = np.sign(np.nansum(np.sign(stack), axis=0))
        exps = np.vstack([e for _, e in scores])
        with np.errstate(all="ignore"):
            exp = np.where(
                np.isnan(exps).all(axis=0),
                np.nan,
                np.nanmedian(np.where(np.isnan(exps), np.inf, exps), axis=0),
            )
        exp[np.isinf(exp)] = np.nan
        return kth * sign, exp


def alarms(
    x: np.ndarray,
    score: np.ndarray,
    expected: np.ndarray,
    threshold: float = 4.0,
    persistence: int = 2,
    direction: Direction = "higher",
    abs_floor: float = 0.0,
) -> np.ndarray:
    """Boolean alarm per point: over threshold in the bad direction, practically significant, and sustained."""
    s = np.nan_to_num(score, nan=0.0)
    if direction == "higher":
        hit = s > threshold
    elif direction == "lower":
        hit = s < -threshold
    else:
        hit = np.abs(s) > threshold
    if abs_floor > 0:
        # Practical significance in the same direction as the alarm: a pool *draining* must never pass as a
        # pool filling up just because some detector's score happened to be positive.
        dev = np.nan_to_num(x - expected, nan=0.0)
        if direction == "higher":
            hit &= dev >= abs_floor
        elif direction == "lower":
            hit &= -dev >= abs_floor
        else:
            hit &= np.abs(dev) >= abs_floor
    if persistence <= 1:
        return np.asarray(hit, dtype=bool)
    run = np.zeros(len(hit), dtype=int)
    for i, h in enumerate(hit):
        run[i] = run[i - 1] + 1 if h and i else int(h)
    return np.asarray(run >= persistence, dtype=bool)


def seasonal_aware(det: Detector, period: int | None) -> Detector:
    return Deseasonalised(det, period) if period else det


def ensemble_for(period: int | None = None) -> Ensemble:
    """Level-shift vote of three detectors; on seasonal series each sees the deseasonalised series."""
    return Ensemble(members=[seasonal_aware(d, period) for d in (RobustZ(), EWMA(), ChangePoint())])


def default_detectors(period: int | None = None) -> list[Detector]:
    out: list[Detector] = [
        RobustZ(),
        EWMA(),
        ChangePoint(),
        Drift(),
        IsolationForestDetector(),
        ensemble_for(None),
    ]
    if period:
        out.insert(3, STLResidual(period=period))
    return out
