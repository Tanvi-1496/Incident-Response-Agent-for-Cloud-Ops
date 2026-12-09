---
id: pm-2026-033
title: "Postmortem PM-2026-033 (synthetic): catalog memory growth"
kind: postmortem
services: [catalog, gateway]
fault_classes: [memory_leak, crash_loop]
actions: [rollout_restart, rollback_deployment]
synthetic: true
---
# PM-2026-033 (synthetic example): catalog memory growth

> Synthetic postmortem written for the AEGIS demo corpus. It describes a fictional incident.

## Summary

Release 2.3.0 of `catalog` cached rendered product pages without a size limit. Memory grew by about 6 MB per
minute until the container was OOM-killed, restarted, and grew again.

## Mitigation and fix

A `rollout_restart` bought 40 minutes. Rolling back to 2.2.9 stopped the growth. The fix bounded the cache.

## Lessons

Saw-tooth memory with restarts after a new version is a deployment regression, not a capacity problem.
