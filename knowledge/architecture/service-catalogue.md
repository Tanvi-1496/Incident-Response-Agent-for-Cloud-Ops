---
id: arch-service-catalogue
title: Meridian service catalogue, owners and SLOs
kind: reference
services: [gateway, catalog, orders, inventory, payments, psp-sim]
fault_classes: []
---
# Meridian service catalogue

| Service | Owner team | Tier | Depends on | SLO |
|---|---|---|---|---|
| gateway | Storefront | 1 | catalog, orders | 99.5% of requests succeed over 30 days |
| catalog | Storefront | 2 | none | 99.0% succeed; p95 latency under 300 ms |
| orders | Checkout | 1 | inventory, payments, PostgreSQL | 99.5% succeed; p95 under 750 ms |
| inventory | Checkout | 1 | PostgreSQL | 99.5% succeed |
| payments | Payments | 1 | psp-sim | 99.5% succeed |
| psp-sim | Payments (simulates an external provider) | external | none | best effort |

## Escalation

- Tier 1 services page the owning team for `sev1` and `sev2` incidents.
- Payments incidents involving the external provider also notify the provider relationship owner.
- A remediation classed HIGH needs explicit authorisation from an approver in the owning team.

## Error budget policy

When the 1-hour burn rate of the gateway availability SLO exceeds 14.4, the `SLOFastBurn` alert pages. While the
error budget is exhausted, only reliability changes may be deployed to tier 1 services.
