---
id: pm-2026-027
title: "Postmortem PM-2026-027 (synthetic): payment provider timeouts"
kind: postmortem
services: [payments, psp-sim, orders]
fault_classes: [dependency_failure]
synthetic: true
---
# PM-2026-027 (synthetic example): payment provider timeouts

> Synthetic postmortem written for the AEGIS demo corpus. It describes a fictional incident.

## Summary

The external payment provider answered 40% of charge requests with 503 for 18 minutes. `payments` and `orders`
error ratios rose; `payments` itself was healthy.

## What went wrong in the response

The on-call engineer restarted `payments` twice. Neither restart helped, because the failure was outside our
systems.

## Lessons

- Check the peer named in `UpstreamErrors` before acting on the caller.
- For the external provider, escalate to the provider relationship owner and degrade gracefully.
