# Observability stack

AEGIS investigates **Meridian**, a small multi-service shop (`gateway → catalog / orders → inventory / payments → psp-sim`)
that runs under Docker Compose (`demo` profile). Meridian is instrumented like a real service and **never announces its
own faults**: AEGIS has to find them in the telemetry.

| Signal | Producer | Store | Query from AEGIS |
|---|---|---|---|
| Metrics (RED/USE) | `prometheus_client` in each Meridian service, cAdvisor-style process metrics | Prometheus 9090 | templated PromQL |
| Recording rules | `observability/prometheus/rules/meridian-red-use.yml` | Prometheus | `service:http_errors:ratio_rate5m`, `service:http_latency_p95:1m`, … |
| Alerts | Prometheus rules → Alertmanager 9093 | — | webhook `POST /api/v1/alerts/alertmanager` |
| Logs (JSON, with `trace_id`) | stdout | Grafana Alloy → Loki 3100 | templated LogQL |
| Traces | OpenTelemetry SDK → OTel Collector | Jaeger 16686 | Jaeger HTTP API |
| Service graph | OTel Collector `servicegraph` + `spanmetrics` connectors | Prometheus (`traces_service_graph_request_total`) | topology builder |
| Dashboards | provisioned | Grafana 3000 | links from the UI |

Grafana Alloy is used instead of Promtail, which reached end of life on 2 March 2026 (see
[ADR-0005](adr/0005-alloy-over-promtail.md) and the Grafana Loki documentation, grafana.com/docs/loki).

## Alert → incident path (verified)

Verified on 9 December 2026 with the full Compose stack:

1. `error_rate=0.35` fault injected into `orders` via `/admin/faults` at 16:05:12 UTC.
2. `HighErrorRate{service="orders"}` went pending at 16:05:41 and fired one minute later.
3. Alertmanager posted to the AEGIS webhook, authenticated with the shared secret (`AEGIS_ALERT_WEBHOOK_SECRET`,
   the same variable and default as the API's; Alertmanager writes it to a private file at start-up).
4. AEGIS opened `INC-0001 — orders: 5xx error ratio 36.24%` (sev2, `detected`) at 16:06:51.

The downstream gateway alerts (`HighErrorRate{gateway}`, `UpstreamErrors{gateway}`) opened a **separate** incident,
`INC-0002`. Ingest deduplicates only by fingerprint or by the same service within 30 minutes. Folding a downstream
symptom into the upstream incident needs the service topology, which is the Correlation Engine's job (Phase 9).

## Webhook security

The webhook is untrusted input: it needs `Authorization: Bearer <secret>` or an `X-Aegis-Signature: sha256=<hmac>`
header. Payloads are size-limited, normalised, and redacted before storage.

## Running it

```powershell
.\scripts\aegis.ps1 init
.\scripts\aegis.ps1 up demo     # core + observability + Meridian + k6 load
.\scripts\aegis.ps1 status
```

The `lite` preset (Postgres, Redis, Qdrant, API, worker, Warden, UI) is what you need for the UI and replay fixtures. It
does not need the observability containers.
