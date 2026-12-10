---
id: rb-upstream-dependency-failure
title: "Runbook: failing upstream dependency"
kind: runbook
services: [orders, payments, psp-sim, gateway]
fault_classes: [dependency_failure]
alerts: [UpstreamErrors]
actions: [collect_diagnostics]
---
# Failing upstream dependency

Alert: `UpstreamErrors` fires when a service records more than 0.5 client errors per second calling a peer.

## Find the real origin

- The caller's errors are a symptom. Check the peer named in the `peer` label: if the peer's own error ratio is
  degraded, the peer is the origin; investigate it instead.
- If the peer looks healthy from its own metrics, the problem may be the network path or the client (timeouts
  set too low, connection limits).

## External payment provider (psp-sim)

`psp-sim` stands in for an external provider: AEGIS cannot remediate it. When it fails, `payments` errors rise and
`orders` checkout fails. Actions: notify the provider owner, consider degrading gracefully (queue payments), and
do not restart `payments`, which would not help.

## Remediation

- Internal peer at fault: follow the runbook for the peer's failure mode.
- External peer: no infrastructure action; escalate with evidence. `collect_diagnostics` (LOW risk) records the
  state for the provider ticket.

Typed steps (compiled and checked by the Runbook Compiler):

```aegis-action
id: record-state-for-escalation
when: [dependency_failure]
action: collect_diagnostics
why: No infrastructure action fixes a failing external peer; record the state for the provider ticket and escalate.
verify: []
```
