---
id: rb-bad-deployment-rollback
title: "Runbook: roll back a bad deployment"
kind: runbook
services: [gateway, catalog, orders, inventory, payments]
fault_classes: [deployment_regression]
actions: [rollback_deployment]
---
# Roll back a bad deployment

Use when errors or latency started within minutes after a new version went live and the error pattern is new.

## Confirm before rolling back

1. The new version appeared (`meridian_build_info`) before the first symptom onset, not after it.
2. The dominant error pattern did not exist before the deployment.
3. The errors are on the service that was deployed, not only on its callers.

If any of these fails, a rollback is unlikely to help: keep investigating.

## Rollback

- Action: `rollback_deployment` with `service` and `to_revision` (the previous version). Risk: HIGH. Needs explicit
  authorisation from an approver in the owning team. Always run the pre-flight dry run first: it checks the
  previous revision exists and that enough replicas remain available during the rollout.
- Database migrations: if the release included a forward-only schema migration, rolling back the code may not be
  enough. The schema error `column ... does not exist` means the code expects a column the database lacks, so the
  old code is the safe side.

Typed steps (compiled and checked by the Runbook Compiler):

```aegis-action
id: roll-back-bad-release
when: [deployment_regression]
action: rollback_deployment
why: The errors began with the new revision; the previous revision is the known-good state.
verify: [error_ratio, latency_p95]
```

## After the rollback

- Error ratio returns to baseline within 5 minutes.
- Record the bad revision in the change log so it is not redeployed.
- Open a follow-up to add a contract test for the failing query.
