# ADR-0005: Grafana Alloy instead of Promtail

**Status:** Accepted

**Context.** The brief suggests Promtail for log shipping to Loki. Grafana Labs announced in Loki 3.4 (February 2025) that Promtail was merging into Grafana Alloy, and Promtail reached **end of life on 2 March 2026**; it is no longer maintained and all new development happens in Alloy.

Sources:
* Grafana Alloy docs — [Migrate from Promtail to Grafana Alloy](https://grafana.com/docs/alloy/latest/set-up/migrate/from-promtail/)
* Grafana Loki docs — [Promtail agent](https://grafana.com/docs/loki/latest/send-data/promtail/)
* Grafana blog — [Grafana Loki 3.4 … Promtail merging into Alloy](https://grafana.com/blog/2025/02/13/grafana-loki-3.4-standardized-storage-config-sizing-guidance-and-promtail-merging-into-alloy/)

**Decision.** Use Grafana Alloy for pod log discovery and shipping to Loki.

**Consequences.** A supported agent with a future; Alloy can also receive OTLP, keeping the option to consolidate collectors later. Configuration uses Alloy's own syntax, which is less commonly found in tutorials.
