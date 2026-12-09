---
id: rb-high-error-rate
title: "Runbook: high 5xx error rate on a service"
kind: runbook
services: [gateway, catalog, orders, inventory, payments]
fault_classes: [error_burst, deployment_regression, dependency_failure, config_change]
alerts: [HighErrorRate, SLOFastBurn]
---
# High 5xx error rate

Alert: `HighErrorRate` fires when more than 5% of a service's requests return 5xx for 2 minutes.

## Triage

1. Find the origin. Compare error-ratio onsets across services: the service whose errors start first is usually
   the origin; callers above it show `UpstreamErrors` for that peer.
2. Check whether the error ratio tracks request volume. A traffic surge with flat capacity points to saturation,
   not a code fault.

## Diagnosis

- Read the dominant error-log pattern on the origin. Schema errors (`UndefinedColumn`, `does not exist`) point to a
  deployment or migration mismatch. Pool timeouts point to connection-pool exhaustion. Connection refused or
  5xx from a peer points to a dependency.
- Check `meridian_build_info` for a version change in the 30 minutes before onset, and the AEGIS change log for
  config changes.

## Remediation

- Version changed shortly before onset and errors are confined to the new version: follow
  `rb-bad-deployment-rollback` (action `rollback_deployment`, HIGH risk, needs authorisation).
- Errors come from a failing dependency: follow `rb-upstream-dependency-failure`.
- No change and no dependency failure: run `collect_diagnostics` (LOW risk, read-only) and escalate to the owning
  team.

## Verification

The error ratio returns below 1% within 5 minutes of the fix and stays there for 10 minutes.
