<div align="center">

# AEGIS

### Autonomous AI Incident Intelligence & Response Platform

*From infrastructure anomalies to evidence-backed resolution.*

**Proof, not prose.**

</div>

---

AEGIS is an AI-assisted SRE platform. It detects incidents, investigates them with a team of specialised agents,
tries to prove its own hypotheses wrong, proposes safe remediations and executes **approved** actions with a
tamper-evident audit trail. It ships with **Meridian**, a small six-service demo system with a full observability
stack, so the whole loop runs on a laptop.

| Principle | What it means in the code |
|---|---|
| **Show the proof** | Every claim cites Evidence Ledger items (`EV-…`): the allowlisted query, its window and a digest of the result. Any item can be re-executed (replay) to check it still holds. |
| **Try to be wrong** | The *Hypothesis Tribunal* runs deterministic falsification tests on every hypothesis before AEGIS concludes; it escalates to a human when the evidence is not conclusive. |
| **Act within guard-rails** | LLMs only *propose* typed actions from a fixed catalogue. The isolated **Warden** validates them with OPA policy, pre-flights them, waits for human approval, executes with a timeout, verifies recovery against an undisturbed baseline and records everything. No LLM output is ever executed as a command. |
| **Measure, don't assert** | The *Proving Ground* scores investigations against ground truth and an alert-only baseline; anomaly detection and retrieval have their own evaluations. Numbers in this repository were measured, with their limits stated. |

## Status

Implemented and verified locally on Docker Compose. See **[PROGRESS.md](PROGRESS.md)** for what is verified, how,
and what is not. In short:

* **Demonstrated live** (Compose, Meridian): detection (Prometheus rules + Sentinel), topology-aware alert
  grouping, multi-agent investigation, Tribunal, root cause, remediation plan → pre-flight → human approval in the
  UI → execution (labelled local simulation) → recovery verification → report; Change Intelligence from build
  versions; all frontend pages on real APIs.
* **Not demonstrated**: investigations with **Gemini** (no API credential in the development environment; every run
  so far used the deterministic heuristic provider, labelled as such everywhere), the Helm chart **on a cluster**
  (validated offline only), and the GitHub Actions workflow (never observed running).

## Quick start (Windows PowerShell)

Requirements: Docker Desktop (about 4 GB of memory for the full demo), Git.

```powershell
git clone https://github.com/Tanvi-1496/Incident-Response-Agent-for-Cloud-Ops.git aegis
cd aegis
.\scripts\aegis.ps1 init        # creates .env with random secrets and prints the demo users' password
.\scripts\aegis.ps1 up full     # core + observability + Meridian + Sentinel (lite | demo | full)
```

Open http://localhost:8080 and sign in as `admin`, `approver`, `responder` or `viewer` with the password `init`
printed. Linux, macOS and WSL: `./scripts/aegis.sh init` and `./scripts/aegis.sh up full`.

| URL | What |
|---|---|
| http://localhost:8080 | AEGIS UI |
| http://localhost:8000/api/docs | API (OpenAPI) |
| http://localhost:3000 · :9090 · :16686 | Grafana · Prometheus · Jaeger (`demo`/`full`) |

### Trigger an incident

```powershell
.\scripts\aegis.ps1 demo inject inventory db_pool_leak   # also: error_burst, latency, cpu, memory_leak
.\scripts\aegis.ps1 demo reset                           # clear every demo fault
```

Within a few minutes the incident appears in **Live Incidents**; the workspace shows the agents, evidence,
hypotheses and Tribunal verdicts; an `approver` approves the proposed action in **Approvals**. Faults and restarts
in Compose are a **local simulation** through Meridian's admin API, and are labelled so in the UI and reports.

### Use Gemini (or another model)

Add `GEMINI_API_KEY=…` to `.env` (never commit it) and restart: `.\scripts\aegis.ps1 up full`. Anthropic, OpenAI and
Ollama are also supported (`AEGIS_LLM_PROVIDER`). Without a key AEGIS falls back to its deterministic heuristic
reasoner and labels every result that used it.

## Architecture

```
Prometheus/Alertmanager ──► /alerts (HMAC) ─┐
Sentinel (anomaly detection) ───────────────┼─► incidents (dedup, topology grouping) ─► Redis job stream
CI/CD ──► /changes/webhook (HMAC)           │
                                            ▼
                  worker: LangGraph investigation
       triage → [infrastructure ‖ logs ‖ deployments] → correlation → RCA → Tribunal → knowledge → conclude
         │ allowlisted queries only (Prometheus, Loki, Jaeger) → Evidence Ledger (EV-…)
         ▼
       remediation graph: plan (catalogue only) → pre-flight → ⏸ human approval → Warden → verify → report
                                                                       │ OPA policy, timeout, rollback, audit
FastAPI (REST + SSE) ◄──► React UI          Postgres · Redis · Qdrant (RAG + incident memory) · OPA
```

* **Backend** (`backend/`): FastAPI, async SQLAlchemy + Alembic, LangGraph with a Postgres checkpointer, provider-
  agnostic LLM router (Gemini default; schema-validated output, repair retry, heuristic fallback, token budget).
* **Warden** (`backend/src/aegis/warden/`): the only component that changes workloads. Compose: Meridian's admin
  API (simulation). Kubernetes: a namespace-scoped ServiceAccount (`deploy/helm`).
* **Frontend** (`frontend/`): React 19, TypeScript, Tailwind, TanStack Query, ECharts, SSE. Pages: Command Center,
  Live Incidents, Investigation Workspace, Approvals, Report, RCA Explorer, Agents, Topology, Metrics, Logs &
  traces, History, Knowledge, Analytics, Proving Ground, Settings & Policies.
* **Decisions**: [docs/adr](docs/adr/README.md). **Blueprint**: [docs/blueprint](docs/blueprint/AEGIS-blueprint.md).

## Documentation

| Topic | Document |
|---|---|
| Progress, verification evidence, known issues, how to resume | [PROGRESS.md](PROGRESS.md) |
| Remediation safety (catalogue, OPA, approvals, verification) | [docs/remediation.md](docs/remediation.md) |
| Sentinel anomaly detection | [docs/sentinel.md](docs/sentinel.md), [evaluation](docs/evaluation/anomaly-detection.md) |
| Knowledge / RAG and incident memory | [docs/knowledge.md](docs/knowledge.md), [evaluation](docs/evaluation/retrieval.md) |
| Proving Ground | [docs/proving-ground.md](docs/proving-ground.md), [latest report](docs/evaluation/proving-ground.md) |
| Observability stack and Meridian | [docs/observability.md](docs/observability.md) |
| Deployment (Compose, Helm, kind) | [deploy/README.md](deploy/README.md) |
| Design system and pages | [docs/design](docs/design/) |

## Development

```bash
cd backend && uv sync --extra ml && uv run pytest          # integration tests need AEGIS_TEST_DATABASE_URL / _REDIS_URL
uv run ruff check src tests && uv run mypy src
cd ../frontend && pnpm install && pnpm typecheck && pnpm lint && pnpm test
node scripts/e2e/live-demo.mjs                  # live end-to-end demo against the running Compose stack
```

## Security

* Secrets live only in `.env` (git-ignored) or Kubernetes Secrets; the backend refuses to start in `prod` with
  development secrets. Alert, change and Warden endpoints are authenticated (HMAC or bearer).
* Logs, alerts, retrieved documents and LLM output are treated as untrusted: redacted, size-capped, schema-validated
  and never executed. Telemetry is queried only through an allowlisted, parameter-validated catalogue.
* Actions: fixed catalogue, OPA policy, role-based approval bound to an action digest and a time window, dry run,
  timeout, rollback where possible, hash-chained audit log (`aegis verify-audit`).

## Licence

[MIT](LICENSE)
