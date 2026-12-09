# Anomaly-detection evaluation (Sentinel)

Measured on 2026-12-09 with `aegis eval anomaly`, on the committed detector code. Every run is logged to MLflow when `MLFLOW_TRACKING_URI` is set.

```powershell
cd backend
uv run aegis eval anomaly                       # synthetic only (~10 s, no download)
uv run aegis eval anomaly --nab                 # + representative NAB subset, 9 series (~1 min)
uv run aegis eval anomaly --full-nab --checkpoint ..\nab-full.jsonl   # all 24 series, resumable
uv run aegis eval anomaly --stl-parity --nab    # robust vs fast STL agreement check (~5 min)
```

## How the benchmark is bounded

- **Time budget.** `--budget-minutes` (default 15) stops the run from starting new series once the budget is spent. The report is then marked **partial**, and partial runs are not logged to MLflow.
- **Checkpoint and resume.** `--checkpoint FILE` appends one JSON line per series × detector as soon as it finishes. Re-running with the same file resumes the run. Each row is keyed to a hash of `detectors.py` and to the threshold and persistence, so stale rows from older code are never reused.
- **Series-major order.** Every detector scores a series before the run moves to the next one. The causal STL fit of a series is computed once and reused, from a cache keyed on the series' bytes, by STL, the deseasonalised ensemble and drift. This order alone took the synthetic set from over 60 s to about 7 s.
- **Fast STL.** Non-robust STL replaces robust STL, as justified by the parity check below.
- **Progress.** One `eval.progress` log line per series.

## STL parity: robust (original) vs fast (current)

24 seasonal series: the 15 synthetic seasonal series plus the 9 NAB-subset series.

| Variant | Precision | Recall | F1 | False alarms / 1k pts | Median delay | Time |
|---|---|---|---|---|---|---|
| robust STL | 0.093 | 0.788 | 0.167 | 7.58 | 2 pts | 284.8 s |
| fast STL | 0.104 | 0.788 | 0.184 | 6.87 | 2 pts | 43.4 s |

The two variants agree on 98.0% of points (alarm vs no alarm), with identical recall and slightly fewer false alarms for the fast variant. The fast variant is 6.6× faster. Robustness already comes from the phase-wise median profile, so robust STL's outer iterations bought nothing here.

## Results: threshold 4 robust sigma, persistence 2

**Synthetic** (30 seeded series: level shift, spike, slow ramp, variance burst and clean; half of them with daily seasonality)

| Detector | Series | Precision | Recall | F1 | False alarms / 1k pts | Median delay (pts) |
|---|---|---|---|---|---|---|
| robust_z | 30 | 1.000 | 0.375 | 0.545 | 0.00 | 1 |
| ewma | 30 | 1.000 | 0.375 | 0.545 | 0.00 | 1 |
| changepoint | 30 | 1.000 | 0.292 | 0.452 | 0.00 | 7 |
| stl (seasonal only) | 15 | 0.720 | 0.917 | 0.806 | 0.39 | 2 |
| drift | 30 | 0.250 | 0.458 | 0.324 | 1.00 | 13 |
| isolation_forest | 30 | 0.206 | 0.833 | 0.330 | 3.11 | 1 |
| **ensemble** (used online) | 30 | 1.000 | 0.583 | 0.737 | 0.00 | 1 |

**NAB representative subset** (9 real series; listed in `NAB_SUBSET` in `backend/src/aegis/sentinel/datasets.py`)

| Detector | Precision | Recall | F1 | False alarms / 1k pts |
|---|---|---|---|---|
| robust_z | 0.051 | 0.667 | 0.094 | 18.73 |
| ewma | 0.297 | 0.429 | 0.351 | 0.36 |
| changepoint | 0.081 | 0.571 | 0.141 | 4.38 |
| stl | 0.082 | 0.714 | 0.146 | 8.47 |
| drift | 0.114 | 0.667 | 0.195 | 5.32 |
| isolation_forest | 0.073 | 0.714 | 0.133 | 11.54 |
| **ensemble** | 0.132 | 0.476 | 0.207 | 2.52 |

NAB delays are blank because NAB labels windows, not onsets.

## What this does and does not show

- **The synthetic set is easy and was used during development.** It informed two design changes: deseasonalising before voting and the drift detector. Treat its numbers as a regression baseline, not as evidence of generalisation.
- **NAB is the held-out check, and every detector is weak on it.** The best F1 is 0.35 (EWMA). The ensemble trades recall for fewer false alarms (2.5 per 1k points). Real metrics have regime changes, outages and heavy tails that a fixed threshold handles poorly.
- **Why the ensemble is still used online.** It has zero false alarms on synthetic data and one of the lowest false-alarm rates on NAB. In AEGIS a false alarm opens an incident and starts an investigation, so false alarms cost more than a late detection. Sentinel also complements the Prometheus alert rules; it does not replace them.
- **This is not the official NAB score.** Scoring is event-level: an alarm event overlapping a labelled window is a true positive, and any other alarm event is a false positive. Alarms within 10 points of each other are merged into one event. The official NAB score instead weights early detection with a sigmoid.
- **Where to improve:** per-signal thresholds, learned from each service's own history.

## Full NAB benchmark (24 series, 137 k points, 49 labelled windows)

The full run completed in **85 s wall time** inside the 15-minute budget. Before series-major caching and fast STL, the same run did not finish in more than 23 CPU-minutes and was stopped.

| Detector | Precision | Recall | F1 | False alarms / 1k pts |
|---|---|---|---|---|
| robust_z | 0.067 | 0.673 | 0.122 | 13.23 |
| ewma | 0.140 | 0.429 | 0.211 | 1.47 |
| changepoint | 0.100 | 0.571 | 0.170 | 3.87 |
| stl | 0.096 | 0.735 | 0.169 | 7.72 |
| drift | 0.118 | 0.633 | 0.199 | 3.92 |
| isolation_forest | 0.102 | 0.816 | 0.181 | 8.22 |
| **ensemble** | 0.134 | 0.490 | 0.210 | 2.64 |

This confirms the subset's picture. The ensemble, EWMA and drift lead on F1 at about 0.2. Recall-heavy detectors (Isolation Forest, STL, robust z) pay for their recall with 8–13 false alarms per 1k points.
