---
id: rb-memory-leak
title: "Runbook: memory growth and leaks"
kind: runbook
services: [gateway, catalog, orders, inventory, payments]
fault_classes: [memory_leak, crash_loop]
alerts: [MemoryGrowth, KubeContainerOOMKilled]
actions: [rollout_restart, collect_diagnostics]
---
# Memory growth and leaks

Alert: `MemoryGrowth` fires when resident memory grows faster than 0.5 MB/s for 5 minutes above 150 MB.

## Diagnosis

- Linear growth that does not track traffic points to a leak; growth that tracks traffic and plateaus is a cache.
- If the container is killed for exceeding its memory limit (OOMKilled) it restarts and memory drops, then
  climbs again: a saw-tooth pattern.
- Capture diagnostics before restarting: `collect_diagnostics` (LOW risk, read-only) records metrics and health.

## Remediation

- `rollout_restart` (MEDIUM risk, needs approval) resets memory. Expect the leak to come back on the same version.
- If the growth started with a new version, treat it as a bad deployment: see `rb-bad-deployment-rollback`.

## Verification

Memory returns to the pre-incident level and growth rate falls below 0.1 MB/s.
