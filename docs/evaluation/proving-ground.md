# Proving Ground — batch PG-20261210-081937

Run 2026-12-10T08:19:37+00:00 · 10 scenarios · LLM providers used: heuristic

Telemetry is seeded synthetic data (aegis.proving.synth), not a live system.

Root cause = concluded and correct. Leading = the top hypothesis is right, concluded or escalated.
False = concluded with a wrong root cause (the costly error). Brier scores the leading hypothesis' confidence.

| Variant | Root cause | Leading | Concluded | False | Action | Brier | Misattributed | Median time | Errors |
|---|---|---|---|---|---|---|---|---|---|
| multi_agent | 60% | 100% | 60% | 0 | 70% | 0.0992 | 0 | 0.5 s | 0 |
| alert_baseline | 50% | 50% | 100% | 5 | n/a | n/a | 0 | 0.0 s | 0 |

## Per scenario (multi_agent)

| Scenario | Truth | AEGIS leading hypothesis | Confidence | Action | Outcome |
|---|---|---|---|---|---|
| bad-deploy-orders | deployment_regression in orders | ✔ deployment_regression in orders | 83% | rollback_deployment ✔ | root_cause_identified |
| pool-exhaustion-orders | db_pool_exhaustion in orders | ✔ db_pool_exhaustion in orders | 87% | rollout_restart, scale_replicas ✔ | root_cause_identified |
| pool-exhaustion-inventory-grouped | db_pool_exhaustion in inventory | ✔ db_pool_exhaustion in inventory | 87% | rollout_restart, scale_replicas ✔ | root_cause_identified |
| cpu-saturation-catalog | cpu_saturation in catalog | ✔ cpu_saturation in catalog | 83% | scale_replicas, rollout_restart ✔ | root_cause_identified |
| memory-leak-payments | memory_leak in payments | ✔ memory_leak in payments | 95% | none ✘ | escalated |
| crash-loop-catalog | crash_loop in catalog | ✔ crash_loop in catalog | 78% | rollback_deployment, collect_diagnostics ✔ | root_cause_identified |
| psp-outage-payments | dependency_failure in psp-sim | ✔ dependency_failure in psp-sim | 54% | none ✔ | escalated |
| latency-regression-gateway | latency_regression in gateway | ✔ latency_regression in gateway | 33% | none ✔ | escalated |
| config-change-payments | config_change in payments | ✔ config_change in payments | 57% | none ✘ | escalated |
| error-burst-catalog | error_burst in catalog | ✔ error_burst in catalog | 95% | collect_diagnostics ✘ | root_cause_identified |
