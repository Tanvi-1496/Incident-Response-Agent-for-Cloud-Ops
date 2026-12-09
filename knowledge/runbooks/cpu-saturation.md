---
id: rb-cpu-saturation
title: "Runbook: CPU saturation"
kind: runbook
services: [gateway, catalog, orders, inventory, payments]
fault_classes: [cpu_saturation, latency_regression]
alerts: [HighCPU, HighLatencyP95]
actions: [scale_replicas, rollout_restart]
---
# CPU saturation

Alert: `HighCPU` fires when a service uses more than 0.7 CPU cores for 5 minutes.

## Diagnosis

- Check request rate first. CPU that rises with traffic is load; CPU that rises with flat traffic is a code path
  (a hot loop, an expensive regex, a retry storm).
- Latency rises with CPU saturation; errors follow only when timeouts are hit.

## Remediation

- Load: `scale_replicas` (MEDIUM risk) within the service's replica bounds.
- Runaway code path on one instance: `rollout_restart` (MEDIUM risk). If it started after a deployment, roll back
  instead.

## Verification

CPU per instance below 0.5 cores and p95 latency at baseline for 10 minutes.
