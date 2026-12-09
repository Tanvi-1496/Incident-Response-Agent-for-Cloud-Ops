---
id: pm-2026-014
title: "Postmortem PM-2026-014 (synthetic): orders 5xx after release 1.7.0"
kind: postmortem
services: [orders, gateway]
fault_classes: [deployment_regression]
actions: [rollback_deployment]
synthetic: true
---
# PM-2026-014 (synthetic example): orders 5xx after release 1.7.0

> Synthetic postmortem written for the AEGIS demo corpus. It describes a fictional incident.

## Summary

Release 1.7.0 of `orders` read a new column, `loyalty_tier`, before the migration that adds it had run. 31% of
checkouts failed for 22 minutes.

## Timeline

- 10:02 orders 1.7.0 rolled out.
- 10:05 `HighErrorRate` on orders; gateway `UpstreamErrors` for orders.
- 10:12 Logs show `UndefinedColumn: column "loyalty_tier" does not exist`.
- 10:20 Rolled back to 1.6.4 (`rollback_deployment`). Errors cleared by 10:24.

## Root cause

Deployment ordering: code that depends on a schema change shipped before the schema change.

## What helped

The error pattern was new and appeared three minutes after the version change, on the deployed service only.

## Actions

- Run migrations as a separate, earlier step in the release pipeline.
- Add a contract test that runs the release's queries against the current production schema.
