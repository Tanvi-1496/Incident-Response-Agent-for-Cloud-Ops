---
id: rb-latency-regression
title: "Runbook: latency regression"
kind: runbook
services: [gateway, catalog, orders, inventory, payments]
fault_classes: [latency_regression, db_pool_exhaustion, cpu_saturation, dependency_failure]
alerts: [HighLatencyP95]
actions: [scale_replicas, rollout_restart]
---
# Latency regression

Alert: `HighLatencyP95` fires when p95 latency exceeds 750 ms for 3 minutes.

## Where is the time going?

1. Traces: find the slowest span in slow traces. If most time is in a client span to a peer, the peer is slow.
2. Pool use: high pool use with flat CPU means requests are queueing for database connections
   (`rb-db-pool-exhaustion`).
3. CPU: high CPU with flat traffic means a code-path regression (`rb-cpu-saturation`).

## Remediation

Follow the runbook for the mechanism found. Scaling helps only when the bottleneck is the service's own CPU, not a
shared database.
