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
| **Measure, don't assert** | The *Proving Ground* scores investigations against ground truth and an alert-only baseline, and a confirmed incident can be frozen into a regression scenario (`aegis freeze`); anomaly detection and retrieval have their own evaluations. Numbers in this repository were measured, with their limits stated. |

## Status

Implemented and verified locally on Docker Compose; not yet run on Kubernetes or with a real LLM key. Details and
evidence: **[PROGRESS.md](PROGRESS.md)**.

| | |
|---|---|
| **Works, demonstrated live** (Compose + Meridian) | Alert and Sentinel detection, dedup and topology grouping, multi-agent investigation, Evidence Ledger, Tribunal, RCA, Change Intelligence, SLO burn-rate early warnings, typed runbook steps (Runbook Compiler), remediation plan → OPA pre-flight → **human approval in the UI** → execution → recovery verification (escalates when it cannot prove recovery) → report → hash-chained audit. All 14 UI pages run on real APIs. |
| **Uses the fallback** | Every investigation so far used the **deterministic heuristic reasoner**: no Gemini key was available. It is labelled per agent call, in reports, and in Settings ("gemini is not configured (no API key): heuristic is answering"). |
| **Simulated** | Meridian (the demo system) and its faults; in Compose, Warden's "restart" calls Meridian's admin API. The UI shows **DEMO · SIMULATED WORKLOAD** on every page. |
| **Needs credentials** | Gemini, Anthropic or OpenAI keys (`.env`); a Kubernetes cluster for the Kubernetes executor. |
| **Tested** | GitHub Actions CI (see below); backend 316 tests (unit + Postgres/Redis/OPA integration), frontend 51, `opa test` 6, Helm lint/render/validation, clean image builds, a browser pass over every route at desktop and phone width. |
| **Not verified** | Gemini against the real API (adapter, timeout and retries tested against fakes and a loopback server only), the Helm chart on a cluster (kind cannot start pods in the development sandbox; commands in deploy/README.md). The scripted live E2E passed **27/27** on 2026-12-10 (fault → Sentinel → RCA → approval in the UI → simulated restart → verified → resolved → report); a later run on the newer images failed and exposed three worker defects, fixed since (see PROGRESS.md) — that run has not been repeated yet. |

## Quick start (Windows PowerShell)

Requirements: Docker Desktop (about 4 GB of memory for the full demo), Git.

```powershell
git clone https://github.com/Tanvi-1496/Incident-Response-Agent-for-Cloud-Ops.git aegis
cd aegis
.\scripts\aegis.ps1 init        # creates .env with random secrets and prints the demo users' password
.\scripts\aegis.ps1 up full     # core + observability + Meridian + Sentinel (lite | demo | full)
```

The first `up` builds the images locally (several minutes); nothing is pulled from a registry except public base
images. Open http://localhost:8080 and sign in as `admin`, `approver`, `responder` or `viewer` with the password `init`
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

### Troubleshooting on Windows

| Symptom | Fix |
|---|---|
| `pull access denied for aegis/backend` (older checkouts) | Fixed: every service that runs the backend image now builds it. `git pull`, then `.\scripts\aegis.ps1 up full`. Never `docker login` for this: the image is local. |
| Build fails with `CERTIFICATE_VERIFY_FAILED` / `SELF_SIGNED_CERT_IN_CHAIN` (corporate proxy) | Export your proxy's root certificate as PEM, then: `$env:AEGIS_EXTRA_CA="C:\certs\corp-root.pem"; docker compose -f docker-compose.yml -f deploy/compose/extra-ca.yml --profile obs --profile demo --profile ml up -d --build` |
| `docker: error during connect` / `Assert-Docker` fails | Start Docker Desktop and wait until it reports *Engine running*. |
| Containers restart or the UI is slow | Give Docker Desktop ≥ 4 GB memory (Settings → Resources), or use `up demo` / `up lite`. |
| Port 8080, 8000, 3000, 5432 … already in use | Stop the other program, or change the left-hand port in `docker-compose.yml`. |
| Script blocked: "running scripts is disabled" | `powershell -ExecutionPolicy Bypass -File .\scripts\aegis.ps1 up full` (affects only that run). |
| Start again from scratch | `.\scripts\aegis.ps1 down` keeps data. `.\scripts\aegis.ps1 reset` **deletes all local AEGIS data** and asks first. |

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

## Kubernetes (Helm)

```bash
kubectl create namespace aegis
kubectl -n aegis create configmap aegis-policies --from-file=policies/aegis
helm upgrade --install aegis deploy/helm/aegis -n aegis
```

API, worker, Sentinel, web, a migrate Job and Warden; Warden gets a namespaced Role only in `warden.namespaces`,
ingress from the API/worker only and egress only to DNS, Postgres, OPA and the API server; a built-in
ValidatingAdmissionPolicy refuses privileged pods and pods without memory limits in those namespaces. The chart
passes lint, rendering and offline validation in CI, but **has not been run on a cluster yet**: see
[deploy/README.md](deploy/README.md) (kind scripts, smoke test, upgrade and removal).

## CI/CD

`.github/workflows/ci.yml` on every push and pull request: backend (ruff, mypy, pytest with Postgres, Redis and OPA),
`opa test`, Helm (lint, three renders, validation), Compose (config, no-pull regression), Windows (PowerShell
parse + PSScriptAnalyzer, backend unit tests), dependency scan (Trivy on lockfiles, dependency review on PRs),
frontend (typecheck, lint, tests, build) and image builds with a Trivy gate (HIGH/CRITICAL with a published fix
fail). `release.yml` publishes images to GHCR only for a `v*` tag. Dependabot opens weekly update PRs. Permissions
are read-only except the release job (`packages: write`). Observed on GitHub for commit `75fe800`: 9 of 10 jobs
passed, including Windows and the Trivy gate on all three images; the Compose job timed out (its check built the
images) and was replaced by a config-level check, whose result is in the Actions tab. `release.yml` has not been
run (no tag pushed).

## Configuration

All settings are environment variables (`AEGIS_*`, see `.env.example`; Compose passes them through). The ones you
are most likely to change:

| Variable | Default | Meaning |
|---|---|---|
| `AEGIS_LLM_PROVIDER` | `gemini` | `gemini`, `anthropic`, `openai`, `ollama`, `replay`, `heuristic` |
| `GEMINI_API_KEY` / `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` | empty | Provider keys; without one the heuristic answers (labelled) |
| `AEGIS_LLM_TIMEOUT_S`, `AEGIS_LLM_HTTP_ATTEMPTS` | `60`, `3` | Per-attempt timeout; attempts for 408/429/5xx before falling back |
| `AEGIS_DATA_MODE` | `demo` | Shown in the UI: `demo`, `live`, `replay` |
| `AEGIS_WARDEN_EXECUTOR` | `compose` | `compose` (Meridian simulation), `kubernetes`, `dryrun` |
| `AEGIS_BOOTSTRAP_ADMIN_PASSWORD` | generated | Password of the four demo users |

## Documentation

| Topic | Document |
|---|---|
| Progress, verification evidence, known issues, how to resume | [PROGRESS.md](PROGRESS.md) |
| Remediation safety (catalogue, OPA, approvals, verification) | [docs/remediation.md](docs/remediation.md) |
| Sentinel anomaly detection | [docs/sentinel.md](docs/sentinel.md), [evaluation](docs/evaluation/anomaly-detection.md) |
| SLO burn rates, error budget and exhaustion forecast | [docs/slo.md](docs/slo.md) |
| Knowledge / RAG, incident memory, Runbook Compiler | [docs/knowledge.md](docs/knowledge.md), [evaluation](docs/evaluation/retrieval.md) |
| Proving Ground | [docs/proving-ground.md](docs/proving-ground.md), [latest report](docs/evaluation/proving-ground.md) |
| Observability stack and Meridian | [docs/observability.md](docs/observability.md) |
| Deployment (Compose, Helm, kind) | [deploy/README.md](deploy/README.md) |
| Design system and pages | [docs/design](docs/design/) |

## Development

```bash
cd backend && uv sync --extra ml && uv run pytest   # integration tests need AEGIS_TEST_DATABASE_URL, _REDIS_URL, _OPA_URL
uv run ruff check src tests && uv run mypy src
cd ../frontend && pnpm install && pnpm typecheck && pnpm lint && pnpm test
AEGIS_UI_URL=http://127.0.0.1:8080 AEGIS_DEMO_PASSWORD=… node scripts/e2e/live-demo.mjs   # live E2E (Playwright)
```

## Security

* Secrets live only in `.env` (git-ignored) or Kubernetes Secrets; the backend refuses to start in `prod` with
  development secrets. Alert, change and Warden endpoints are authenticated (HMAC or bearer).
* Logs, alerts, retrieved documents and LLM output are treated as untrusted: redacted, size-capped, schema-validated
  and never executed. Telemetry is queried only through an allowlisted, parameter-validated catalogue.
* Actions: fixed catalogue, OPA policy, role-based approval bound to an action digest and a time window, dry run,
  timeout, rollback where possible, hash-chained audit log (`aegis verify-audit`).
* Compose: no privileged containers; every service has a memory limit; every published port binds to 127.0.0.1.
  One trade-off: Grafana Alloy (profile `obs`) mounts the Docker socket to discover container logs. `:ro` does not
  limit the Docker API, so treat the `obs` profile as trusted local tooling; on Kubernetes the chart does not use it.

## Licence

[MIT](LICENSE)
