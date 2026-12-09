---
id: rb-crash-loop
title: "Runbook: crash loop or service down"
kind: runbook
services: [gateway, catalog, orders, inventory, payments]
fault_classes: [crash_loop, config_change, deployment_regression]
alerts: [ServiceDown, KubePodCrashLooping]
actions: [rollback_deployment, collect_diagnostics]
---
# Crash loop or service down

Alert: `ServiceDown` fires when Prometheus cannot scrape a service for 1 minute; `KubePodCrashLooping` when a pod
restarts repeatedly.

## Diagnosis

- Read the last log lines before exit: missing configuration (`KeyError`, `missing env`) points to a config
  change; an import or schema error points to a bad deployment.
- A crash that started with a new version: roll back (`rb-bad-deployment-rollback`).
- A crash after a configuration change: revert the change through the normal change process.

## Remediation

Restarting a crash-looping service does not help: it crashes again for the same reason. Prefer
`rollback_deployment` (HIGH risk) when a version change is implicated.
