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

## Settings

`AEGIS_SENTINEL_INTERVAL_S` (30), `AEGIS_SENTINEL_LOOKBACK_MINUTES` (90), `AEGIS_SENTINEL_STEP_S` (15), `AEGIS_SENTINEL_THRESHOLD` (4.0), `AEGIS_SENTINEL_PERSISTENCE` (3), `AEGIS_SENTINEL_RESOLVE_AFTER_S` (300).

## MLflow

The Compose `mlflow` service uses the official `ghcr.io/mlflow/mlflow:v3.18.1` image. The AEGIS image carries only `mlflow-skinny`, a client that cannot serve.

MLflow 3 starts Huey GenAI job workers by default. These measured about 1.8 GB and were OOM-killed at 384 MB and at 768 MB, so `MLFLOW_SERVER_ENABLE_JOB_EXECUTION=false` is set. With it, the server runs in about 365 MB, under a 512 MB limit.

## Live verification (2026-12-09)

- **Live running:** Sentinel ran against the live Compose stack and discovered and watched 6 Meridian services. All cycles completed without errors.
- **False alarm (fixed):** it raised one false alarm, INC-0004, on inventory pool utilisation.
  - **The data:** a quantised 0.6 → 0.8 step, then a *drop* to 0.2, was flagged as "drift up".
  - **Cause:** the practical-significance check was direction-blind, and the floor was too small for a 5-connection pool.
  - **Fix:** both are fixed, with a regression test built from the live pattern.
