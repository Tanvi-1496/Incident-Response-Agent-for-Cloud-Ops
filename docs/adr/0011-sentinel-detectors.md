# ADR-0011: Sentinel detector design and benchmark bounds

**Status:** Accepted (2026-12-09)

## Context

Phase 8 needs statistical anomaly detection that raises alerts rules miss. It must run cheaply in a laptop-sized container and must not silently normalise sustained faults. It also needs a benchmark that cannot stall development.

## Decision

1. **Online detector.** A 2-of-3 ensemble (robust z, EWMA, GLR change-point), deseasonalised by causal STL when a period is known. A drift detector covers leak-type signals.
2. **Open anomalies are judged against the pre-onset baseline** (`still_anomalous`), not by re-running adaptive detectors.
3. **Change-point uses an in-house O(n) GLR scan rather than ruptures PELT.** The measurement was 196 s vs 0.3 s on the synthetic set, with identical intent.
4. **STL runs non-robust,** with robustness from phase medians. It agrees with robust STL on 98.0% of points, with equal recall, and is 6.6× faster.
5. **The benchmark is series-major, checkpointed (JSONL, keyed by detector code hash), time-budgeted (15 min default) and partial-aware.** A representative 9-series NAB subset is the default; the full 24-series run is a separate resumable command.
6. **MLflow server uses the official image,** with job execution disabled.

## Consequences

- Sentinel is precise on clean faults but weak on real NAB data (F1 ≈ 0.2). This is documented, not hidden.
- Prometheus rules remain the primary alert source.
- Per-signal learned thresholds are future work.
