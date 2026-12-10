# SLO burn-rate forecaster

Blueprint feature F15. Code: `backend/src/aegis/slo/forecast.py`, the Sentinel hook `slo_cycle` in
`backend/src/aegis/sentinel/service.py`, the API `backend/src/aegis/api/routers/slo.py` and the Command Center
panel `frontend/src/pages/SloPanel.tsx`.

## What it does

Two availability SLOs are defined, both 99.5% over 30 days:

| SLO | Service | Good event |
|---|---|---|
| `gateway-availability` | gateway | checkout request answered without a 5xx |
| `orders-availability` | orders | order request answered without a 5xx |

Burn rates use the multi-window, multi-burn-rate method from Google's *SRE Workbook*, chapter 5 ("Alerting on
SLOs"). A burn rate is the bad-request fraction divided by the error budget (1 − objective). At a burn rate of 1,
the budget runs out exactly at the end of the period.

| Level | Rule | Meaning |
|---|---|---|
| page | (1 h > 14.4 and 5 min > 14.4) or (6 h > 6 and 30 min > 6) | fast burn: a large share of the budget is going in hours |
| ticket | (1 d > 3 and 2 h > 3) or (3 d > 1 and 6 h > 1) | slow burn: nothing pages, but the budget runs out before the period ends |
| ok | neither | within budget |
| no_data | no request traffic in any window | never an alert |

- **Inputs.** Burn rates come from the allowlisted per-minute `error_ratio` and `request_rate` queries, weighted by
  traffic.
- **Coverage.** A window counts only when data covers at least 90% of it. The remaining budget is computed over
  the covered part of the period, which the result reports as `coverage_s`.
- **The forecast is arithmetic, not a model.** It divides the remaining budget by the 1-hour burn rate to give the
  time until the budget is exhausted if nothing changes. It is shown in whole days.

## Early warnings

Every 5 minutes, the Sentinel evaluates every SLO.

- **Raising.** At page or ticket level, it raises `SLOBudgetBurn` once: sev2 for page, sev3 for ticket. The alert
  carries the burn rates, the remaining budget and the forecast. It goes through the normal ingestion path, so it
  opens (or joins) an incident that AEGIS investigates like any other alert. The investigation priors for
  `SLOBudgetBurn` are error burst, deployment regression and dependency failure.
- **Resolving.** When the SLO is back at `ok`, the Sentinel sends the resolved alert.

The Prometheus rule `SLOFastBurn` already pages on the fast branch for the gateway. The forecaster adds the slow
burn, which a threshold alert cannot see.

## API and UI

- `GET /api/v1/slo` returns burn rate per window, level, remaining budget and exhaustion forecast for each SLO.
  - Any authenticated user can call it.
  - It returns 503 when telemetry is unavailable.
- `GET /api/v1/slo/windows` returns the window names, shortest first.
- The **SLO error budgets** panel on the Command Center shows the same figures. "No data" is shown as such, never
  as healthy.

## Tests

- `backend/tests/unit/test_slo.py` covers:
  - a steady small error rate;
  - a slow burn (ticket, with a forecast of about 12 days);
  - a fast burn (page);
  - short history judging only the windows it covers;
  - no traffic;
  - traffic weighting with gaps;
  - an exhausted budget.
- `backend/tests/integration/test_slo_sentinel.py` covers:
  - a slow burn raising one `SLOBudgetBurn` through real ingestion, without repeating it every cycle;
  - the alert staying raised while the long windows still burn after recovery;
  - the alert resolving once they clear;
  - the API's authentication and its 503.
- `frontend/src/pages/CommandCenterPage.test.tsx` covers the panel.
