---
id: pm-2026-021
title: "Postmortem PM-2026-021 (synthetic): inventory connection pool leak"
kind: postmortem
services: [inventory, orders, gateway]
fault_classes: [db_pool_exhaustion, latency_regression]
actions: [rollout_restart]
synthetic: true
---
# PM-2026-021 (synthetic example): inventory connection pool leak

> Synthetic postmortem written for the AEGIS demo corpus. It describes a fictional incident.

## Summary

An error path in `inventory` reservation returned early without releasing its database connection. Over 40
minutes the pool filled; reservations then timed out and checkout latency rose above 2 seconds.

## Detection

`DatabasePoolSaturated` on inventory fired first, followed by `HighLatencyP95` on inventory and orders, and
`UpstreamErrors` on orders for inventory. CPU stayed flat.

## Mitigation

`rollout_restart` of inventory released the leaked connections; latency recovered in 2 minutes. The leak
returned after 35 minutes until the fix (release the connection in a `finally` block) shipped.

## Lessons

- Pool use rising steadily while traffic is flat is a leak, not load.
- Restarting is a mitigation, not a fix: schedule the code fix immediately.
