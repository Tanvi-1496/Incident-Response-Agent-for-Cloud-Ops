# Sentinel: anomaly detection

Sentinel is a separate process (`aegis sentinel`, Compose profile `ml`). It watches every service's key signals and raises alerts through the same ingestion path as Alertmanager: fingerprinting, dedup, grouping and an investigation job. **It never uses an LLM.**

## What it watches

Services are discovered each cycle from Prometheus, using the allowlisted `service_inventory` template.

| Signal (catalogue template) | Alert name | Detectors | Practical floor |
|---|---|---|---|
| `error_ratio` | `AnomalousErrorRate` (sev2) | ensemble | 1 percentage point |
| `latency_p95` | `AnomalousLatency` | ensemble | 50 ms |
| `db_pool_utilisation` | `AnomalousPoolUtilisation` | ensemble + drift | 25 points (pools move in 1/size steps) |
| `memory_rss` | `AnomalousMemoryGrowth` | ensemble + drift | 20 MB |
| `cpu_usage` | `AnomalousCPU` | ensemble | 0.05 cores |

Triage has fault-class priors for these alert names (`ALERT_FAULT_PRIORS`).

## Detectors (`backend/src/aegis/sentinel/detectors.py`)

All detectors are causal (point *i* is scored only from points before it). Scores are in robust-sigma units.
- **robust_z:** trailing median and MAD.
- **ewma:** a control chart. Points already in alarm are down-weighted so the fault does not become the baseline instantly.
- **changepoint:** a single-change GLR/CUSUM scan with cumulative sums, O(window). ruptures' PELT did the same job about 60× slower (measured), so it is not used online.
- **stl:** STL trend plus a phase-median seasonal profile, with a noise scale taken from a held-out period. Used only for series with a known period.
- **drift:** the least-squares slope over 120 points, expressed as total drift in noise sigma. It catches slow leaks that adaptive baselines follow without alarming.
- **isolation_forest:** evaluated for comparison, not used online.
- **ensemble (online):** at least 2 of robust_z, EWMA and changepoint must agree. On seasonal series each member sees the deseasonalised series.

An alarm needs all three of these:
- a score at or above the threshold (4) in the signal's bad direction;
- a deviation of at least the practical floor, *in the same direction*;
- `sentinel_persistence` consecutive points.

## Sustained faults stay open

Adaptive baselines absorb a fault in a few minutes. Re-running the detectors would therefore "resolve" an incident that is still happening; the unit test shows this happens after about 20 minutes.

Once an anomaly is open, Sentinel asks a different question: are the newest points still outside the band of the baseline **frozen before the onset**? This is `still_anomalous`. The alert resolves only after the signal has been back inside that band for `sentinel_resolve_after_s` (default 5 min).

The alert's `starts_at` is the first alarmed point (the onset), not the detection time, so MTTD is honest.

Coverage: `tests/unit/test_sentinel.py` and `tests/integration/test_sentinel.py` (open → still open at 25 min → resolved after recovery).

## Routine levels of bounded resources

A restart empties a connection pool, and the refill back to its everyday level looks like a step up to the drift
detector. For `db_pool_utilisation` (`Watch.routine`), a new alarm also needs `above_routine_level`. The newest
`persistence` points must all be above the signal's routine level, which is the higher of two medians, each taken over
every point before the onset, disturbed or not:
- the 90-minute look-back;
- the last 24 hours (`ROUTINE_HISTORY`, 5-minute step; one extra Prometheus query, made only when a new pool alarm is
  about to open).

A pool at saturation always counts. With fewer than 20 earlier points in both, the detection stands.

Why not the undisturbed baseline alone: during the 2026-12-09 demo runs, other incidents' windows covered every
orders point from 15:56 to 18:52, so `confirmed_against_undisturbed` had nothing to compare with and (by design)
let the detection stand. Why 24 hours as well as the look-back: after a cold start the look-back holds only the
warm-up. On 2026-12-10, orders went from 40% to its everyday 80% over half an hour, and INC-0027 was raised at
07:31 with the look-back check alone.

**Measured** by replaying the Sentinel's own `assess` and confirmation code minute by minute over the stored
Prometheus series (12-09 17:30 to 12-10 08:06), with only the incident windows known at each moment:

| Service | No check | Look-back only | Look-back + 24 h |
|---|---|---|---|
| orders (no pool fault ever injected) | 4 alarms at 80%, its routine level | 1 (07:31 after the cold start, INC-0027) | **0** |
| inventory | 6: 3 at 100%, 3 at 60–80% | 5: 4 at 100%, 1 at 80% | 5, all at 100%. Alarms at a routine 60–80% are raised instead when the pool saturates, e.g. 19:17 → 19:26 and 19:54 → 20:07 |

The orders series behind INC-0013 (12-09 18:46) and INC-0027 (12-10 07:31) are unit-test fixtures. Meridian exports
no restart signal, so restart windows themselves cannot be excluded; this check does not need them. Trade-off: a leak
that settles below saturation at a level the pool already held for most of the day is left to the Prometheus rule
`DatabasePoolSaturated` and the other watches (error ratio, latency).

## MLflow registry (opt-in)

The detection config (threshold and persistence) can be promoted through the MLflow Model Registry instead of being
set by hand. Code: `backend/src/aegis/sentinel/registry.py`; tests: `tests/unit/test_sentinel_registry.py`.

1. `aegis eval anomaly --promote` runs the offline evaluation, logs it to MLflow, and registers the config as a new
   version of `aegis-sentinel-config`. The artefact is `config/sentinel-config.json`, and the version is tagged with
   its gate metrics and the detector-code hash.
2. **The promotion gate** (pure function `gate`) judges the online **ensemble**, not the best single detector. It
   refuses partial evaluations and values outside threshold 2–10 or persistence 1–10. It also refuses a candidate whose F1
   is below the champion's on any shared dataset, or whose false alarms per 1,000 points rise by more than 5%.
   Refused versions stay registered, tagged `promotion=refused` with the reasons.
3. Passing versions get the `champion` alias. The previous champion is recorded.
4. With `AEGIS_SENTINEL_USE_REGISTRY=true` and `MLFLOW_TRACKING_URI` set, the Sentinel and the worker load the
   champion at start-up. The worker needs it so that recovery verification uses the same threshold. They refuse it
   if it is out of bounds or was evaluated with different detector code, and fall back to the settings when the
   registry is unreachable. The config in force is logged as `sentinel.detection_config` with its source.

The default is off, so a fresh install behaves exactly as the settings say.

**Verified live (2026-12-10)** against the Compose MLflow server (`docker compose --profile ml run --rm sentinel aegis
eval anomaly --promote ...`):
1. Threshold 4 / persistence 3 was registered as version 1 and promoted (no champion yet); ensemble F1 0.703.
2. Threshold 8 / persistence 6 was registered as version 2 and **refused**: "synthetic: F1 0.0800 below champion
   0.7027".
3. With `AEGIS_SENTINEL_USE_REGISTRY=true`, `apply_champion` loaded `registry:aegis-sentinel-config/1`.

The NAB datasets need internet access and were not part of this run; the gate compares only datasets that both
versions were evaluated on.

## SLO early warnings

Every 5 minutes, the Sentinel also runs the SLO burn-rate forecaster. A slow or fast burn of an error budget raises
`SLOBudgetBurn` once, as a pre-incident that is investigated like any other alert, and resolves it once the burn is
back within budget. See [slo.md](slo.md).

## Settings

`AEGIS_SENTINEL_INTERVAL_S` (30), `AEGIS_SENTINEL_LOOKBACK_MINUTES` (90), `AEGIS_SENTINEL_STEP_S` (15), `AEGIS_SENTINEL_THRESHOLD` (4.0), `AEGIS_SENTINEL_PERSISTENCE` (3), `AEGIS_SENTINEL_RESOLVE_AFTER_S` (300), `AEGIS_SENTINEL_USE_REGISTRY` (false).

## MLflow

The Compose `mlflow` service uses the official `ghcr.io/mlflow/mlflow:v3.18.1` image. The AEGIS image carries only `mlflow-skinny`, a client that cannot serve.

MLflow 3 starts Huey GenAI job workers by default. These measured about 1.8 GB and were OOM-killed at 384 MB and at 768 MB, so `MLFLOW_SERVER_ENABLE_JOB_EXECUTION=false` is set. With it, the server runs in about 365 MB, under a 512 MB limit.

## Live verification (2026-12-09)

- **Live running:** Sentinel ran against the live Compose stack and discovered and watched 6 Meridian services. All cycles completed without errors.
- **False alarm (fixed):** it raised one false alarm, INC-0004, on inventory pool utilisation.
  - **The data:** a quantised 0.6 → 0.8 step, then a *drop* to 0.2, was flagged as "drift up".
  - **Cause:** the practical-significance check was direction-blind, and the floor was too small for a 5-connection pool.
  - **Fix:** both are fixed, with a regression test built from the live pattern.
