# AEGIS Pages — Layout and Data Specification

Every page lists its API source. A page without a working source renders a designed empty state that names the missing source; it never shows invented numbers.

| # | Page | Route | Layout | Data (API) |
|---|---|---|---|---|
| 1 | Command Center | `/` | Row 1: service health strip (one cell per service, glyph + SLO) · Row 2: active incidents (8 cols) + MTTR/MTTA/MTTD stats with sample sizes (4 cols) · Row 3: incident trend chart (8) + agent activity (4) · Row 4: recent changes (6) + top affected services (6) | `/overview`, `/incidents?status=open`, `/analytics/summary`, `/changes`, `/topology/health` |
| 2 | Live Incident Operations | `/incidents` | Filter bar (status, severity, service, mode) + virtualised table; dedup cluster count per row; bulk acknowledge | `/incidents`, SSE `incident.*` |
| 3 | Investigation Workspace | `/incidents/:key` | See `investigation-workspace.md` | many |
| 4 | Agent Activity Monitor | `/agents` | Left: agent roster with aggregate stats (runs, success rate, mean duration, tokens, retries). Right: Decision Graph for a selected run (React Flow, ELK layout): nodes = agent steps, tool calls, evidence, hypotheses, tests, actions | `/agents/stats`, `/incidents/{key}/decision-graph` |
| 5 | RCA Explorer | `/rca` | Hypothesis table across incidents (status, confidence, fault class, verified?) + calibration chart (predicted confidence vs operator-confirmed accuracy) + refutation reasons | `/rca/hypotheses`, `/analytics/calibration` |
| 6 | Infrastructure Topology | `/topology` | Full-bleed graph (services, deployments, pods, nodes, data stores); health overlay; **Blast radius** mode: pick a node to highlight upstream/downstream impact with weights | `/topology`, `/topology/blast-radius?node=` |
| 7 | Metrics & Observability | `/metrics` | Service selector → RED board (rate, errors, duration) + USE board (CPU, memory, restarts) from vetted PromQL templates; each panel shows its query; link to Grafana | `/telemetry/metrics/templates`, `/telemetry/metrics/query` |
| 8 | Log Intelligence Explorer | `/logs` | Service + window → Drain3 template clusters (count, first/last seen, novelty) + raw lines for a template (redacted) + jump to trace | `/telemetry/logs/templates`, `/telemetry/logs/lines` |
| 9 | Remediation Approval Center | `/approvals` | Pending queue (left) + detail (right): evidence, RCI decomposition, pre-flight, approve/reject · tab: history · tab: audit chain verification | `/actions?status=pending_approval`, `/actions`, `/audit/verify` |
| 10 | Historical Incident Intelligence | `/history` | Search (text + filters) → results with similarity score; recurrence chart by fault class/service; open postmortem or replay | `/incidents/search`, `/analytics/recurrence` |
| 11 | Knowledge Base / Runbooks | `/knowledge` | Document list (kind, source, licence, chunks) + retrieval playground: query → ranked chunks with dense/sparse/rerank scores and citations | `/knowledge/documents`, `/knowledge/search` |
| 12 | Analytics & Reliability | `/analytics` | MTTD/MTTA/MTTR trends; incidents by severity; cost and tokens per incident; Proving Ground scoreboard (by variant, with n and CI) | `/analytics/*`, `/proving/runs` |
| 13 | Settings & Security Policies | `/settings` | Tabs: Profile & role · Users (admin) · Policies (risk tiers, Rego source, read-only) · LLM routing & budgets · System status (dependency health) | `/me`, `/users`, `/policies`, `/system/status` |
| + | Replay Studio | `/incidents/:key/replay` | Scrubber over the incident's event log and checkpoints; panels show state as of the scrub time | `/incidents/{key}/replay` |
| + | Postmortem | `/incidents/:key/postmortem` | Paper mode, printable | `/incidents/{key}/report` |
| + | Design gallery | `/design` | All components with sample props, clearly labelled as samples | none |
| + | Sign in | `/login` | Wordmark, form | `/auth/token` |
