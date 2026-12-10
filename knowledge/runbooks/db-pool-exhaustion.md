---
id: rb-db-pool-exhaustion
title: "Runbook: database connection pool exhaustion"
kind: runbook
services: [orders, inventory]
fault_classes: [db_pool_exhaustion, latency_regression]
alerts: [DatabasePoolSaturated, HighLatencyP95]
actions: [rollout_restart, scale_replicas]
---
# Database connection pool exhaustion

Alert: `DatabasePoolSaturated` fires when `meridian_db_pool_in_use / meridian_db_pool_size` stays at or above 90%.

## Symptoms

- Latency rises first (requests queue for a connection), then errors follow: `timeout acquiring database
  connection from pool`.
- Callers report upstream timeouts for the affected service.
- CPU is usually flat: the service is waiting, not working.

## Common causes

1. **Connection leak**: a code path checks out connections and never returns them. Pool use climbs steadily and
   never falls, even when traffic drops.
2. **Slow queries**: connections are held longer; pool use tracks traffic.
3. **Traffic surge** beyond what the pool can serve.

A leak is the likely cause when pool use rises monotonically while request rate is flat.

## Remediation

- Leak: `rollout_restart` of the affected service (MEDIUM risk, needs approval) releases leaked connections
  immediately. It is a mitigation: the leak returns until the code is fixed.
- Surge: `scale_replicas` (MEDIUM risk) adds capacity; check the database connection limit first, because every
  replica adds a full pool.
- Do not raise `DB_POOL_SIZE` during an incident without checking the database's `max_connections`.

Typed steps (compiled and checked by the Runbook Compiler):

```aegis-action
id: restart-leaking-service
when: [db_pool_exhaustion]
action: rollout_restart
why: A rolling restart releases leaked connections at once. It is a mitigation; the leak returns until the code is fixed.
verify: [db_pool_utilisation, latency_p95]
```

```aegis-action
id: add-capacity
when: [db_pool_exhaustion]
action: scale_replicas
params: {replicas: 2}
why: For a traffic surge, a second replica adds a pool's worth of capacity. Check the database connection limit first.
verify: [db_pool_utilisation, latency_p95]
```

## Verification

Pool use falls below 70% and p95 latency returns to baseline within 5 minutes.
