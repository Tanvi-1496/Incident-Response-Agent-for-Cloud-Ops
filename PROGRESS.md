# AEGIS — Progress Tracker and Handover

_Last updated: 2026-12-09. This file is the single source of truth for where development stands; a new session should
be able to continue from it alone._

Status vocabulary used below: **Implemented** (code exists) · **Tested** (unit tests pass) · **Integration-tested**
(tests against real Postgres/Redis pass) · **Demonstrated** (verified on the live Compose stack) · **Blocked**.

## Phase status

| Phase | Title | Status |
|---|---|---|
| 0–1 | Discovery, architecture, ADRs | ✅ Complete |
| 2 | Design system + frontend foundation | ✅ Foundation complete (tokens, components, shell, API/SSE clients, login, gallery). Feature pages are Phase 11. |
| 3 | Backend, database, auth, audit | ✅ Integration-tested |
| 4 | Observability stack + Meridian demo app | ✅ Demonstrated |
| 5 | Alert ingestion, dedup, lifecycle | ✅ Demonstrated |
| 6 | LangGraph orchestration + agents (triage, 3 specialists, RCA) | ✅ Demonstrated |
| 7 | RAG knowledge + validated memory | ✅ Demonstrated |
| 8 | Sentinel anomaly detection + MLflow | ✅ Integration-tested, demonstrated live (one false alarm found and fixed) |
| 9 | RCA + Hypothesis Tribunal | 🟡 Tribunal, Evidence Ledger, correlation, replay, decision graph, **topology from traces + blast radius + topology-aware grouping (integration-tested; topology snapshot verified live; grouping not yet demonstrated live)**. **Remaining:** Change Intelligence API |
| 10 | Remediation engine (Warden) | ✅ **Demonstrated** end to end on Compose (INC-0012: detection → RCA → plan → pre-flight → approval → restart → verified → resolved → report) |
| 11 | Frontend pages on real APIs | 🟡 **Demonstrated** (browser, live stack): Command Center, Live Incidents, Investigation Workspace, Approvals, Report, Agents (Decision Graph), Topology. **Remaining:** RCA Explorer, Metrics, Logs, History, Knowledge, Analytics, Settings & Policies (honest placeholders today) |
| 12 | Proving Ground scenarios + benchmarks | 🟡 Seeded fixture generator exists; scenario catalogue/runner/report remain |
| 13 | Docker/K8s/Helm | 🟡 Images + Compose done; Helm/kind remain |
| 14 | CI/CD | ⬜ |
| 15 | Docs, portfolio material, final zip | ⬜ |

## Completed work by phase (what, where, verified how)

### Phase 6 — investigation graph
* Graph (`backend/src/aegis/orchestration/graph.py`): load_context → triage → Send(infrastructure, logs, deployments) →
  correlate → rca → tribunal → knowledge → conclude. Postgres checkpointer, per-node timeouts, retry policies.
* Worker (`orchestration/worker.py`): Redis-stream jobs `investigate` and `memorise`, per-incident Redis lock.
* LLM router (`llm/`): Gemini default (`gemini-3.8-flash` / `gemini-pro-latest`), Claude, OpenAI, Ollama, replay;
  schema validation + one repair retry + fallback to deterministic heuristics; per-incident token budget; usage rows.
* **Demonstrated:** inventory DB-pool leak (INC-0003) → `root_cause_identified`, pool exhaustion 79%, CPU refuted.
* Fixes this phase: window dilution by recovery (worst 2-min segment test, 0/3000 noise false positives); symptom
  hypotheses winning on restated signals; Loki zero-fill; Jaeger client-side error filter.

### Phase 7 — knowledge (`backend/src/aegis/knowledge/`, `knowledge/`)
* 14-doc corpus; section-aware chunks; bge-small (fastembed) or hashing fallback; in-process BM25; RRF; optional
  cross-encoder rerank (off by default — measured +0.46 s/query, no recall gain); Qdrant or in-memory store;
  collections keyed by corpus digest. `aegis knowledge ingest`, `aegis eval retrieval`.
* Validated memory: only human-confirmed root causes (`POST /incidents/{key}/feedback` verdict `confirm_root_cause`).
* Knowledge node records `kb:retrieval` evidence, never changes confidence. **Demonstrated** live (Qdrant + bge).
* Measured: `docs/evaluation/retrieval.md` (hybrid Recall@5 0.944, MRR 0.979 on 24 queries — optimistic, same author).
* Bug found by tests: `operator_feedback.verdict` too short → migration `0002`.

### Phase 8 — Sentinel (`backend/src/aegis/sentinel/`, `docs/sentinel.md`, ADR-0011)
* Detectors (causal): robust z, EWMA, GLR change-point, STL (phase-median seasonal), drift, Isolation Forest;
  online ensemble = 2-of-3 (robust z, EWMA, change-point), deseasonalised when a period is known; drift for pool/memory.
* Service: discovers services from Prometheus, raises `Anomalous*` alerts through `ingest_alert` (dedup, incident,
  investigation job). **Sustained faults stay open:** once open, judged against the baseline frozen before onset.
* Benchmark (the NAB bottleneck — resolved): series-major order + STL cache + fast STL + JSONL checkpoint keyed by
  detector code hash + 15-min budget + partial marking + progress logs.
  - Synthetic + 9-series NAB subset: **58 s**. Full 24-series NAB: **85 s** (previously > 23 CPU-min, never finished).
  - STL parity robust vs fast: 98.0% point agreement, equal recall, 6.6× faster.
  - Results: `docs/evaluation/anomaly-detection.md`. Honest headline: ensemble F1 0.74 synthetic, **0.21 on NAB**.
* MLflow: official `ghcr.io/mlflow/mlflow:v3.18.1`, job execution disabled (1.8 GB → ~365 MB). Runs logged.
* **Demonstrated:** live Sentinel watched 6 Meridian services; produced one false alarm (INC-0004, quantised pool
  step + drop flagged as drift up) → fixed (direction-aware floor, per-signal pool floor 0.25) + regression test.
  _The running `aegis-sentinel-1` container still has the pre-fix image until the next rebuild._

### Phase 10 — remediation (`backend/src/aegis/remediation/`, `warden/`, `api/routers/actions.py`, `docs/remediation.md`)

* Catalogue + strict params; policy in Python and Rego (OPA 1.5.1, `opa test` 6/6), both must allow, fail closed.
* Warden service (`aegis warden`, port 8100): token auth, pre-flight (6 checks + state digest), execute (re-validate,
  policy with approvals, state-digest binding, per-target lock, timeout), rollback, audit chain. Executors: dryrun,
  compose (labelled local simulation via Meridian `/admin/restart`), kubernetes.
* Remediation Planning agent (`planner.py`): `Literal` action schema, deterministic sanitiser (component-scoped,
  allowlisted namespace/service, unknown citations removed), offline fault→action baseline.
* RCI (`rci.py`): five weighted, explained components (diagnosis, fit, risk, pre-flight, history).
* Remediation graph (`graph.py`): plan → preflight → `interrupt()` → execute → verify → report; thread id stored on
  proposals (migration 0003); resumed by the worker's `approval` job; redelivered decisions ignored.
* Approval API: tier roles (LOW responder, MEDIUM approver, HIGH admin + authorise_high + reason), TTL,
  action digest, audit; re-run pre-flight; reject; rollback; reports; Warden health.
* Recovery verification (`verify.py`): re-collects the action's `fixes` signals into the Evidence Ledger, judges
  the post-settle window against the pre-incident baseline (verified / failed / inconclusive).
* Reporting agent (`report.py`): deterministic facts + narrative with evidence keys grounded to the ledger.
* Worker: jobs run concurrently (bounded by `AEGIS_WORKER_CONCURRENCY`); remediation planned automatically after a
  root cause (`AEGIS_AUTO_PLAN_REMEDIATION`). **Bug found live and fixed:** redis-py 8's default 5 s socket timeout
  raced the 5 s blocking read and crash-looped the idle worker (28 restarts); now 30 s, and Redis errors in the
  loop are survived. Worker/Sentinel got heartbeat health checks (they had inherited the API's HTTP probe and were
  reported unhealthy); Warden has an HTTP health check.
* Tests: `tests/unit/test_remediation_engine.py` (11), `tests/integration/test_remediation.py` (4: approved restart
  → executed → verified → resolved → report, with role/digest/double-approval refusals and audit order; failed
  recovery → escalated → rollback; rejection executes nothing; Warden unreachable → escalated, nothing cleared).

#### Live demonstration (Compose, 2026-12-09) — four runs; the first three exposed real defects

| Run | What happened | Root cause | Fix + regression test |
|---|---|---|---|
| 1 | Escalated, message said "67 %; below the 60 % bar" | Investigated within seconds of the first alert, before evidence matured; misleading escalation text | `investigation_settle_s` (150 s from first alert); conclude lists the unmet criteria; a new alertname joining an escalated incident re-investigates (max 2) — `test_reinvestigation.py` |
| 2 | Pool hypothesis refuted | Quantised pool (20 % steps) pinned at 100 % judged "normal" by a σ test | USE-method saturation verdict (`QueryTemplate.saturation`) — `test_telemetry.py` |
| 2 | Generic error alerts ranked first in triage | Every alert voted equally across all its priors | Specificity-weighted votes, callers weight 0 — `test_triage.py` |
| 3 | Correct RCA (INC-0011), but restart would not have cleared the fault | Meridian `/admin/restart` kept runtime faults in memory | Restart now resets to environment faults (build defects survive, runtime faults do not) — `test_demo.py`; ACT-0001 rejected as superseded |
| 4 | **Full success (INC-0012)** | — | see below |

Run 4 (`aegis demo inject inventory db_pool_leak` at 18:31:12 UTC):
* 18:35:30 Sentinel `AnomalousPoolUtilisation` → INC-0012 → triage → specialists → Tribunal: **H1 database
  connection pool exhaustion in inventory, 87 % → 95 %, survived 3/3 tests**, cites PM-2026-021 → plan
  ACT-0003 `rollout_restart` (RCI 90, pre-flight cleared) and ACT-0004 `scale_replicas` (pre-flight
  `executor_support` failed — correct, Compose cannot scale) → `approval_pending`.
* 18:35:42 approved by `approver` via `POST /actions/ACT-0003/approve` (digest-bound) → Warden compose executor
  (labelled local simulation) restarted Meridian inventory → `verifying`.
* 18:37:42 **verified**: db_pool_utilisation, memory_rss, error_ratio, latency_p95 all recovered (EV-000347..350)
  → `resolved` → grounded summary report (5.4 kB). Audit: `warden.preflight`, `action.approved`,
  `warden.execute_started`, `warden.execute_succeeded`.
* Honest caveats: detection took ≈4 min after injection (Sentinel needs a sustained run). The 30-min pre-incident
  window overlapped run 3's leftover elevation, which widened the pool band to ±1.19 — wider than the metric's
  range, so that one signal could not have failed. **Fixed after the run:** a point at a resource's saturation
  level now always counts as bad in verification (`test_judge_saturated_resource_is_never_recovered_by_a_wide_band`).
  Investigation used the deterministic heuristic router (no LLM key in the sandbox).

### Phase 9/10/11 — verification cycle (2026-12-09, live runs 5 and 6)

| Found | Where | Fix + regression test |
|---|---|---|
| One inventory fault opened **3 incidents in 13 ms** | concurrent Alertmanager requests vs check-then-insert | transaction advisory lock in `ingest_alert` — `test_concurrent_grouping.py` (fails without the fix) |
| Report said "via the **None** executor" and lost the local-simulation label | wrong key path into `result.execution` | fixed; `test_remediation.py` now asserts the exact line (the old test passed on timeline text) |
| A resolved incident could be acknowledged (distorts MTTA) | API and UI | API 409 (`test_api_core.py`); UI hides the button; E2E checks both |
| Report rendered as raw markdown text | ReportPage | react-markdown + GFM, raw HTML never rendered (Vitest injects `<img onerror>`; E2E asserts no `img/script/iframe`) |
| Approval Center evidence chips did nothing | ApprovalsPage | open the workspace Ledger on the item (`?evidence=`; E2E-checked) |
| 37 px overflow on every page at 390 px | top bar | compact search; demo label kept but shortened on phones |
| Pool band ±1.19 (wider than the metric) in run 4 | verification baseline overlap | saturated points always count as bad (`test_judge_saturated_…`) |

Run 6 (fault 19:00:24 → INC-0019 detected 19:02:31 → approved **in the browser** 19:04:57 → resolved after
verification): RCA H1 pool exhaustion in inventory 78 % (3 tests survived); ACT-0011 `rollout_restart` RCI 84;
execution `{"executor":"compose","simulated":true}`; audit approval/execute_started/execute_succeeded 1/1/1 and the
chain verifies; report states "via the compose executor (local simulation)"; exactly one inventory incident.
Duplicates from run 5 (before the race fix) were rejected/closed through the API with recorded reasons.

New since Phase 10: `GET /analytics/summary` (medians and p90 with sample sizes; null, not 0, when empty);
`aegis/topology` (Jaeger dependencies → sanitised graph, snapshots refreshed by the Sentinel every 5 min; verified
live: 6 services, 5 call paths); `GET /topology`, `POST /topology/refresh` (responder, audited),
`GET /incidents/{key}/blast-radius`; grouping of dependants' alerts into the dependency's open incident.

## Tests (all actually run)

| Date | Suite | Result |
|---|---|---|
| 2026-12-09 19:13 | Backend unit + integration, `uv run pytest` (Postgres + Redis + OPA) | **208 passed** (27 s) |
| 2026-12-09 19:13 | ruff check, ruff format, mypy --strict on `src` (109 files) | Clean. `mypy tests` is not clean (≈38 typing errors in test files, pre-existing style); not enforced |
| 2026-12-09 19:13 | Frontend: typecheck, ESLint, Vitest (7 files, 35 tests) | Passed |
| 2026-12-09 19:05 | `scripts/e2e/live-demo.mjs` (live run 6, approval through the UI) | **16/16 product checks passed**; the script's own mobile step crashed (script bug, fixed) |
| 2026-12-09 19:11 | Browser rechecks (Playwright, 1440 px and 390 px) | 7 pages: 0 px horizontal overflow at 390 px; no console errors |
| 2026-12-09 | `aegis eval retrieval` (Qdrant + bge) | See docs/evaluation/retrieval.md |
| 2026-12-09 | `aegis eval anomaly --nab`, `--full-nab`, `--stl-parity` | Complete; see docs/evaluation/anomaly-detection.md |

## Known issues / limitations

* The login endpoint rate-limits (429) aggressive polling scripts — by design; poll with one token.
* Topology-aware grouping is integration-tested only: in run 6 (before it was deployed) the orders and gateway
  symptoms opened their own incidents (INC-0018, INC-0020). A dependant's alert that arrives *before* its cause's
  is linked, not merged. A fresh live run is the first task of the next milestone.
* Verification baselines are contaminated by back-to-back demo runs (the 30 min before an incident can contain the
  previous fault; INC-0016 showed a pool baseline of 1.0). The saturation guard keeps verdicts correct; a proper
  fix (exclude other incidents' active periods) is a redesign, deferred. Space demo runs ≥ 30 min apart.
* The Agents page shows wall-clock seconds per run ("0s" for fast heuristic runs); the Command Center has ms.
* An escalated incident can absorb unrelated alerts on the same fingerprint within the 30-min dedup window.
* Retrieval and synthetic-anomaly numbers are optimistic (author-labelled / used during development).
* Sentinel is weak on real NAB data; Prometheus rules remain the primary alert source.
* fastembed model download fails inside containers behind a TLS-intercepting proxy → hashing fallback (logged);
  pre-seed the `models` volume (docs/knowledge.md).

## How to resume development (handover)

* **Run tests:** `cd backend; uv run pytest` (integration tests need `AEGIS_TEST_DATABASE_URL` and
  `AEGIS_TEST_REDIS_URL`, e.g. compose postgres with a database `aegis_test` and Redis db 15).
* **Lint/type:** `uv run ruff check src tests; uv run ruff format src tests; uv run mypy src`.
* **Stack:** `scripts/aegis.ps1` (Windows) / `scripts/aegis.sh`; Compose profiles `obs`, `demo`, `ml`.
* **Fault injection (Meridian):** `POST http://<service>:8080/admin/faults` from inside the Compose network with
  `Authorization: Bearer $MERIDIAN_ADMIN_TOKEN` (dev default `dev-only-meridian-admin-token`), body e.g.
  `{"db_pool_leak": 0.05}`; `{"reset": true}` clears; `POST /admin/restart` is the Compose-mode "pod restart"
  (drops leaked connections/memory). Fields: error_rate, error_message, latency_ms, cpu_burn,
  memory_leak_mb_per_min, db_pool_leak.
* **Conventions:** British spelling; every telemetry query goes through the allowlisted catalogue
  (`telemetry/catalogue.py`); every important claim cites evidence keys; LLM output is schema-validated and never
  executed; commits are small and authored as `Tanvi-1496`.

## Next tasks (in order)

1. **Next milestone — remaining Phase 11 pages** on existing APIs where they exist (History, RCA Explorer,
   Settings & Policies with audit log + users + system status), plus one live E2E run (also demonstrates
   topology grouping live). Metrics/Logs/Knowledge pages need small read-only query APIs first.
2. Phase 9: Change Intelligence API (deploy/config changes → correlation).
3. Phase 12 Proving Ground; Phase 13 Helm/kind; Phase 14 CI (run the backend gate, frontend gate, and the E2E
   script on Compose); Phase 15 docs, zip, PowerShell commands.

## Decisions confirmed by the owner

Gemini default (provider-agnostic) · MIT licence · commits as `Tanvi-1496` (history not rewritten) · laptop-friendly
modular environment · autonomous build mode (ask only for credentials, personal authorisation, irreversible actions).
Technical decisions taken autonomously are recorded in `docs/adr/` (0001–0011).
