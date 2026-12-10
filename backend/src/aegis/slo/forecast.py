"""SLO burn-rate forecaster (blueprint F15).

Availability SLOs are judged with the multi-window, multi-burn-rate method of Google's *SRE Workbook*
(chapter 5, "Alerting on SLOs"): a burn rate is the bad-request fraction divided by the error budget
(1 - objective); a rate of 1 spends exactly the budget over the SLO period.

* **page**: (1 h > 14.4 and 5 min > 14.4) or (6 h > 6 and 30 min > 6). The Prometheus rule ``SLOFastBurn``
  already pages on the fast branch for the gateway.
* **ticket**: (1 d > 3 and 2 h > 3) or (3 d > 1 and 6 h > 1). This is the slow burn that nobody notices until the
  budget is gone. The Sentinel raises it as an **early warning** (``SLOBudgetBurn``), a pre-incident that AEGIS
  investigates through the normal ingestion path.

The forecast is arithmetic, not a model: the remaining budget divided by the current (1 h) burn gives the time until
the budget is exhausted if nothing changes. Burn rates come from the allowlisted per-minute ``error_ratio`` and
``request_rate`` series, weighted by traffic. A window counts only when at least 90% of it is covered by data, and
the budget is computed over the covered part of the period, which is reported (``coverage_s``).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any

WINDOWS: dict[str, int] = {
    "5m": 300,
    "30m": 1800,
    "1h": 3600,
    "2h": 7200,
    "6h": 21600,
    "1d": 86400,
    "3d": 259200,
}
PAGE = ((("1h", "5m"), 14.4), (("6h", "30m"), 6.0))
TICKET = ((("1d", "2h"), 3.0), (("3d", "6h"), 1.0))
MIN_COVERAGE = 0.9
FETCH_STEP_S = 60


@dataclass(frozen=True)
class SLO:
    name: str
    service: str
    objective: float  # e.g. 0.995 = 99.5% of requests succeed
    period_days: int
    description: str

    @property
    def budget(self) -> float:
        return 1.0 - self.objective


SLOS = (
    SLO(
        "gateway-availability",
        "gateway",
        0.995,
        30,
        "Checkout requests through the gateway answered without a 5xx",
    ),
    SLO("orders-availability", "orders", 0.995, 30, "Order API requests answered without a 5xx"),
)


@dataclass
class Evaluation:
    slo: str
    service: str
    objective: float
    period_days: int
    burn: dict[str, float | None]  # window -> burn rate (None: window not covered by data)
    level: str  # page | ticket | ok | no_data
    budget_remaining: float | None  # fraction of the period's budget left (may be negative)
    exhaustion_s: (
        float | None
    )  # seconds until the budget is gone at the current 1 h burn; None if not burning
    coverage_s: float  # seconds of data the budget was computed over
    reason: str


def bad_fraction(
    errors: list[list[float]],
    requests: list[list[float]],
    start: float,
    end: float,
    step_s: int = FETCH_STEP_S,
) -> tuple[float | None, float]:
    """Traffic-weighted share of bad requests in [start, end] and the seconds covered by data. Pure."""
    req = {round(t): v for t, v in requests if start <= t <= end}
    bad = total = 0.0
    n = 0
    for t, e in errors:
        if not start <= t <= end:
            continue
        r = req.get(round(t))
        if r is None or r != r or e != e:  # missing or NaN
            continue
        bad += e * r
        total += r
        n += 1
    covered = n * step_s
    return (bad / total if total > 0 else None), covered


def burn_rates(
    errors: list[list[float]],
    requests: list[list[float]],
    now: float,
    budget: float,
    step_s: int = FETCH_STEP_S,
) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    for name, seconds in WINDOWS.items():
        frac, covered = bad_fraction(errors, requests, now - seconds, now, step_s)
        out[name] = (frac / budget) if frac is not None and covered >= MIN_COVERAGE * seconds else None
    return out


def level(burn: dict[str, float | None]) -> str:
    def fires(rules: tuple[tuple[tuple[str, str], float], ...]) -> bool:
        for (long_w, short_w), factor in rules:
            a, b = burn.get(long_w), burn.get(short_w)
            if a is not None and b is not None and a > factor and b > factor:
                return True
        return False

    if all(v is None for v in burn.values()):
        return "no_data"
    return "page" if fires(PAGE) else "ticket" if fires(TICKET) else "ok"


def evaluate(
    slo: SLO, errors: list[list[float]], requests: list[list[float]], now: float, step_s: int = FETCH_STEP_S
) -> Evaluation:
    """Pure: burn rates, alert level, remaining budget and time to exhaustion for one SLO."""
    burn = burn_rates(errors, requests, now, slo.budget, step_s)
    period_s = slo.period_days * 86400
    frac, covered = bad_fraction(errors, requests, now - period_s, now, step_s)
    remaining = None if frac is None else 1.0 - frac * covered / (slo.budget * period_s)
    current = burn.get("1h")
    if remaining is None or current is None or current <= 0:
        exhaustion = None
    elif remaining <= 0:
        exhaustion = 0.0
    else:
        exhaustion = remaining * period_s / current
    lv = level(burn)
    if lv == "no_data":
        reason = "not enough traffic data for any burn-rate window"
    elif lv == "page":
        reason = (
            "fast burn: budget being spent at more than 6x the sustainable rate in a short and a long window"
        )
    elif lv == "ticket":
        reason = "slow burn: spending the budget faster than the period allows over hours to days"
    else:
        reason = "within budget"
    return Evaluation(
        slo.name,
        slo.service,
        slo.objective,
        slo.period_days,
        {k: (round(v, 3) if v is not None else None) for k, v in burn.items()},
        lv,
        round(remaining, 4) if remaining is not None else None,
        round(exhaustion, 0) if exhaustion is not None else None,
        covered,
        reason,
    )


async def evaluate_all(now: datetime, backend: Any = None) -> list[dict[str, Any]]:
    """Fetch the series through the allowlisted catalogue and evaluate every SLO."""
    from aegis.telemetry.backends import get_backend
    from aegis.telemetry.catalogue import get_template

    backend = backend or get_backend()
    start = now - timedelta(seconds=max(WINDOWS.values()))
    out = []
    for slo in SLOS:
        series: dict[str, list[list[float]]] = {}
        for name in ("error_ratio", "request_rate"):
            t = get_template(name)
            res = await backend.fetch(
                t, t.render({"service": slo.service}), {"service": slo.service}, start, now, FETCH_STEP_S
            )
            got = res.get("series") or []
            series[name] = got[0]["points"] if got else []
        out.append(asdict(evaluate(slo, series["error_ratio"], series["request_rate"], now.timestamp())))
    return out
