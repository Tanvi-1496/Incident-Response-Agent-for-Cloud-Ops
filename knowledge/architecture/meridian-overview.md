---
id: arch-meridian-overview
title: Meridian architecture overview
kind: reference
services: [gateway, catalog, orders, inventory, payments, psp-sim]
fault_classes: []
---
# Meridian architecture overview

Meridian is a small online shop used as the system under investigation in the AEGIS demo. Six services run from
one codebase; `MERIDIAN_ROLE` selects the role.

## Request paths

- **Browse**: client → `gateway` `GET /api/products` → `catalog` `GET /products` (in-memory catalogue).
- **Checkout**: client → `gateway` `POST /api/checkout` → `orders` `POST /orders` → `inventory` `POST /reserve`
  → `payments` `POST /charge` → `psp-sim` (simulated external payment provider).

A failure in a service deeper in the checkout path shows up as upstream errors in every caller above it. The
service whose own errors start first is usually the origin; callers report `http_client_errors_total` for the
failing peer.

## Data stores

`orders` and `inventory` each use a PostgreSQL connection pool (`DB_POOL_SIZE`, default 10). Pool use is
exported as `meridian_db_pool_in_use` and `meridian_db_pool_size`. When the pool is exhausted, requests wait up to
2 seconds for a connection and then fail with `timeout acquiring database connection from pool`.

## Telemetry

- Metrics: RED metrics per service and route, process CPU and memory, pool use, build version
  (`meridian_build_info{version=...}`).
- Logs: JSON lines on stdout with `level`, `msg`, `trace_id`. Only errors and slow requests are logged in normal
  operation, so a quiet log stream is expected when healthy.
- Traces: OpenTelemetry spans for server and client calls, exported to Jaeger.

## Deployments

Each deployment changes the `version` label of `meridian_build_info`. Deployment records are written to the AEGIS
change log. A version change that precedes an error spike by a few minutes is the classic signature of a bad
deployment, but correlation alone does not prove cause.
