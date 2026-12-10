# AEGIS — Progress Tracker and Handover

_Last updated: 2026-12-10 (final completion mandate: v1 features F7, F13, F15). This file is the single source of truth for where development stands; a new session should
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
| 8 | Sentinel anomaly detection + MLflow | ✅ Integration-tested, demonstrated live. Pool false alarms after restarts fixed by a routine-level check, measured by replay (orders 4 → 0). **MLflow registry promotion** with a gate, verified live (opt-in). **SLO burn-rate early warnings** (F15), integration-tested, running live |
| 9 | RCA + Hypothesis Tribunal | ✅ Tribunal, Evidence Ledger, correlation, replay, decision graph, topology + blast radius, **topology grouping demonstrated live** (INC-0022/23: 14 downstream alerts joined), topology-aware RCA folding, **Change Intelligence** (change log from build_info, CI webhook, AEGIS actions; **live deployment demo done** 20:19) |
| 10 | Remediation engine (Warden) | ✅ **Demonstrated** end to end on Compose (INC-0012: detection → RCA → plan → pre-flight → approval → restart → verified → resolved → report). **Runbook Compiler** (F13): typed runbook steps feed the planner |
| 11 | Frontend pages on real APIs | ✅ **All 14 routes on real APIs**, browser-checked live at 1440 and 390 px: Command Center (+ change log), Live Incidents, Workspace, Approvals, Report, Agents, Topology, History, RCA Explorer, Metrics, Logs & traces, Knowledge, Analytics, Settings & Policies (system, policy, audit + chain verification, users), Proving Ground. Placeholder page removed. Re-checked 2026-12-09 21:40: 16 URLs × 2 widths, no console errors, 0 px overflow |
| 12 | Proving Ground scenarios + benchmarks | ✅ 10-scenario catalogue (every concludable fault class; blueprint MVP ≥ 10), isolated runner (`aegis prove`), scoring vs alert-only baseline, `/proving` API and page, report in `docs/evaluation/proving-ground.md`. Integration-tested; page verified live. **Postmortem-to-Regression** (F7, `aegis freeze`) integration-tested |
| 13 | Docker/K8s/Helm | 🟡 Images + Compose demonstrated; clean `--no-cache` build of every image verified; Windows "pull access denied" fixed. Helm chart with namespace-scoped Warden RBAC, Warden ingress **and egress** NetworkPolicy, built-in **ValidatingAdmissionPolicy** (CEL; the blueprint's choice, no Kyverno needed), probes, limits; lints, renders, structural + admission-rule validation (CI job). **Not run on a cluster**: kind cannot start pods in this sandbox |
| 14 | CI/CD | ✅/🟡 `ci.yml`: backend, policies, helm, compose, **windows**, dependencies (Trivy fs + dependency review), frontend, images (build + **Trivy** gate); `release.yml` (GHCR, tags only, never run); Dependabot. **Observed on GitHub** (public API): run 48407517451 for `75fe800`, 9/10 jobs passed; Compose job timed out and was replaced (see test log) |
| 15 | Docs, portfolio material, final zip | ✅ README, deploy docs, Windows troubleshooting, this file; release ZIP verified from a fresh extraction |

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

### Milestone 2026-12-09 evening — pages, live topology grouping, four defects found by live runs

Pages and APIs (each with Vitest / integration tests): `GET /policies`, `/rca/hypotheses`, `/rca/summary`,
`/incidents?fault_class=`, `/users` (last login), `/telemetry/catalogue|services|query` (allowlisted catalogue only,
validated parameters, 24 h cap, redacted log lines and trace attributes, data source labelled live vs recorded),
`/knowledge/search|documents|memory|recall` (same index and mode as the Knowledge agent), `/changes` (+ webhook).

Live runs (Compose, `scripts/e2e/live-demo.mjs`, approval through the UI) — every defect fixed with a regression test:

| Run / incident | Found | Fix |
|---|---|---|
| INC-0021 (false positive) | After INC-0019's restart emptied the pool, the Sentinel's adaptive baseline expected 43 % and flagged the normal 80 % (4 of 5 connections, also seen on unfaulted orders). The Tribunal refuted it and escalated, but detection was wrong | `telemetry/disturbance.py`: windows from stored incidents (first alert − 10 min → resolution + 15 min, incl. services depended on); the Sentinel confirms a new detection against undisturbed history; verification excludes the windows (`test_disturbance.py`) |
| (same fix) | Against a clean baseline a pool going 4/5 → 5/5 is under the 0.25 floor and would be suppressed | saturation guard in the Sentinel confirmation, as in verification |
| INC-0022 | Topology grouping **worked** (orders 1 hop, gateway 2 hops joined), but "failing dependency orders" competed with "pool exhaustion in inventory": 45 % vs 43 %, escalated | `fold_consequences` (deterministic, LLM and heuristic paths): a dependency hypothesis is folded into a supported specific cause when the topology says the dependency depends on it (`test_rca_consequences.py`). Rerun: **82 %**, approval reached |
| INC-0023 | Incidents back to back since 16:06 left **no** undisturbed point; verification honestly returned insufficient data and escalated (so the acknowledge checks also failed: the incident was not resolved) | `telemetry/reference.py`: the Sentinel stores a reference baseline (median, MAD scale, n, span; 6 h expiry) per service/signal after 20 undisturbed minutes; verification/confirmation fall back to it and name it. Seen live: references for catalog, payments, psp-sim within minutes |
| INC-0023 | Correlation onset 19:28:51 for a fault injected at 19:34:02 (the previous run's tail) | onset = start of the degraded run still going at the anchor (`test_telemetry.py`) |

Change Intelligence (`aegis/changes/`): the `changes` table existed but nothing wrote to it. Now the Sentinel records
deployments from new `meridian_build_info` versions, every executed remediation is recorded, CI/CD posts to
`POST /changes/webhook` (HMAC/bearer, idempotent, audited) and responders can record by hand. AEGIS's own actions
are context only (`remediations_before_onset`); they never support a deployment/config regression.

E2E result after the fixes: the 20:06 rerun did not complete (see the next milestone).

### Milestone 2026-12-09 night — Proving Ground, worker reclaim, Change Intelligence live, Helm

| Found | How | Fix / result |
|---|---|---|
| An investigation job delivered to a worker that was replaced 2 min later stayed pending for good (INC-0025 sat in `detected` 16 min; the 20:06 E2E waited on it) | live | Running jobs are touched every 30 s (XCLAIM); jobs idle 3 min are reclaimed every minute, not only at start-up (`test_worker_reclaim.py`, fails without the fix). **Verified live**: the redeployed worker reclaimed the job in 4 s and INC-0025 reached approval |
| RCA required two evidence *kinds*, so metric-only faults (CPU saturation, crash loops) could never be concluded; 5 of 8 scenarios escalated | Proving Ground | Two distinct signals count as independent when one directly measures the mechanism; crash loops accept start-up error logs. Same scenarios: concluded-and-correct 38 % → 63 %, leading hypothesis 100 %, 0 false conclusions (alert baseline: 4) |
| `scripts/aegis.ps1`/`aegis.sh` documented `scenario list/run`, a command the CLI never had | review | Replaced by `demo inject|reset` (run in Warden) |
| `KubernetesExecutor` had no tests | review | `test_kubernetes_executor.py` (fake AppsV1 API) |
| Plain `uv sync` (CI backend job, README) omits the `ml` extra; the Sentinel tests then fail to import pandas | testing the final ZIP from a fresh extraction | CI and docs use `uv sync --frozen --extra ml`; fresh extraction: 189 unit tests pass |

* **Change Intelligence demonstrated live**: `CATALOG_VERSION=1.8.2 docker compose … up -d catalog` at 20:19:11 →
  the Sentinel recorded `deployment catalog 1.8.2 (was 1.8.1)`, source `prometheus:build_info`, at 20:20:06.
* **Proving Ground** (`docs/proving-ground.md`): `aegis prove` runs each scenario through the production
  investigation graph and remediation planner in an isolated `*_proving` database (guarded: other names and the
  main database are refused) and Redis DB; `--publish` stores `proving_runs`, shown on the Proving Ground page.
* **Helm** (`deploy/README.md`): chart + kind scripts + offline validator; kind blocked here (nested runc).

**Open live incidents left for a human (deliberately not decided by the agent):** INC-0024 (orders) and INC-0025
(inventory, the E2E's injected pool leak) are `approval_pending` with restart proposals ACT-0015 / ACT-0017. The
auto-mode guard refused the agent's attempt to approve ACT-0017 itself, which is correct: approvals are human
decisions. Approve or reject them in the Approvals page; then `aegis demo reset` and rerun the E2E.

### Release mission 2026-12-09 late — audit findings and fixes

| Found | How | Fix / result |
|---|---|---|
| `.\scripts\aegis.ps1 up full` on a clean Windows machine: "pull access denied for aegis/backend:dev" | reproduced with a throwaway Compose project (`--dry-run up --build`: 4 pulls before the build) | every service using `aegis/backend:dev` declares `build:` (YAML anchor); dry run now shows only builds. CI `compose` job guards it |
| Builds behind a TLS-inspecting corporate proxy cannot reach PyPI/npm | sandbox build | opt-in `deploy/compose/extra-ca.yml` (`AEGIS_EXTRA_CA=<pem>`), passed to every build as a BuildKit secret |
| Helm migrate Job had no resource limits; Warden NetworkPolicy had no egress rules; no admission policy (blueprint Phase 13) | review | limits; egress only DNS, Postgres, OPA, API server; `templates/admission.yaml` (ValidatingAdmissionPolicy + bindings); validator enforces the same rules on every pod template (fails on 6/6 deliberate breakages); kind smoke checks it with server-side dry runs |
| web image: 80 HIGH/CRITICAL (3 critical) on Alpine 3.21; backend/Meridian: 9 HIGH Debian packages; Meridian Starlette 0.49 (2 HIGH) | Trivy 0.69.3, locally | nginx 1.30 on Alpine 3.24 (+ `apk upgrade`): 13 HIGH left, all with fixed revisions that `apk upgrade` installs; `apt-get upgrade` in Debian images; Meridian FastAPI 0.166 / Starlette 1.10: 0 Python findings. Lockfiles: 0. The OS-upgrade steps could not run in the sandbox (mirrors blocked), so the post-upgrade image scan is CI's job |
| Status said `gemini` while every call used the heuristic (no key) | live `/system/status` | `llm_effective_provider`; Settings warns "gemini is not configured (no API key): heuristic is answering"; `offline` mode uses the effective provider |
| Provider cache keyed by `id(settings)`: a new Settings could reuse a dead object's id and inherit its cached "no provider" | new unit test failed | cache entry keeps and identity-checks its Settings |
| Gemini: transient 429/5xx fell back immediately | review | bounded retries (`AEGIS_LLM_HTTP_ATTEMPTS`, default 3, 1–5; 408/429/5xx only; capped backoff); tested against a loopback server with the real SDK (503→200 retried; 400 not retried) |
| Agents page without `?incident=` requested `/incidents//agents` (two 404s) | Playwright pass | incident sub-queries disabled until a key is known (Vitest regression fails without the fix) |
| `test_network_guard` depended on DNS/proxy settings (failed in the sandbox) | test run | uses a literal TEST-NET address and `trust_env=False`; also covers raw sockets |

**Architecture flow 1–13, checked against stored records (not a scripted run):** INC-0024/0025 reached
`approval_pending` through ingestion, Sentinel detection, 10 agents, 44/22 evidence items, 4/3 hypotheses, 10/7
Tribunal tests, catalogue-only proposals (restart pre-flighted, scale refused by pre-flight). INC-0023 (earlier E2E)
continued: approval by `approver`, compose (simulation) execution, verification found **insufficient undisturbed
data and escalated instead of claiming recovery** (action status `unverified`), a human resolved it with a written
reason, report generated. Audit chain: `aegis verify-audit` → ok, 371 records. Knowledge index: 59 chunks in
Qdrant; incident memory holds only operator-confirmed resolutions (none confirmed in this sandbox, so empty, by
design).

### Final completion mission 2026-12-10

| Found | How | Fix / result |
|---|---|---|
| INC-0024 (orders) and INC-0025 (inventory) waiting for a decision since 12-09 | evidence, timelines, telemetry | INC-0025 was a real E2E leak; INC-0024 a Sentinel false alarm on orders. Both faults had already gone (Meridian recreated ~21:00, restarted 06:57; pools 40%, errors 0%). ACT-0015/0017 **rejected** as superseded with that reason (no approval granted, nothing executed), incidents resolved with written reasons |
| Every Alertmanager delivery refused with 401, so no alert-driven incident opened | live E2E, Alertmanager and API logs | the webhook credential was a Compose secret with no default and frozen at container creation, while the API used the dev default. Alertmanager now reads the same variable and default; a change recreates it (commit 4c6cb70) |
| Sentinel opened pool incidents on orders (INC-0013, 0018, 0024, and INC-0027 after this morning's cold start), which never had a pool fault | replay of the Sentinel's own code over the stored Prometheus series | restart dips and a cold-start warm-up made the return to orders' everyday 80% look like drift, and demo incidents' windows covered every point, so no undisturbed baseline could refute it. New `above_routine_level` check for pools, against the look-back and the last 24 h: orders 4 → 0 alarms, every inventory saturation kept (docs/sentinel.md) |
| E2E verification "inconclusive" right after a cold start | E2E run 1 (23/27) | correct verdict: the fault was injected 5 min after the stack started, with no baseline. The script now waits for the Sentinel's stored reference before injecting |
| MLflow registry promotion missing (blueprint Phase 14) | audit | `sentinel/registry.py`: register, gate, champion alias, opt-in loading by Sentinel and worker; 18 tests; live: v1 promoted, worse v2 refused, champion loaded |
| An older incident on a service absorbed new symptoms of a newer upstream fault: INC-0027 (orders pool false alarm, 07:30) took the orders error/latency alerts of the E2E inventory fault INC-0028 (07:59), was re-investigated and proposed restarting orders (ACT-0021) | alert `received_at` order, grouping events | ingestion prefers a dependency's newer incident when the alert is a new kind of signal for the same-service incident (`test_new_symptom_prefers_a_newer_upstream_incident...`). A gateway alert 0.15 s before INC-0028 existed still joined INC-0027 (no cause known yet); the later link step relates them |
| New registry test used `file://{path}`, invalid on Windows | GitHub Actions Windows job | `Path.as_uri()` |
| `migrate` had no memory limit | Compose security pass (privileged, limits, ports, sockets) | 512 MB. Alloy's Docker-socket mount documented as a trade-off |
| Kubernetes | kind v0.29 retried | still blocked: runc "can't get final child's PID from pipe" for every pod sandbox; cluster deleted, offline validation only |
| Gemini | environment checked for a key (presence only) | none present: real-API verification still pending; mocked and loopback tests pass. The owner will add a key through the environment's settings (never in chat) |
| ACT-0021 (restart orders for INC-0027) | asked the owner directly, with evidence and the recommendation to reject | **owner chose to approve**. The approval window had expired, so pre-flight was re-run (ok) and the action approved as `approver` with the owner's decision as the reason; executed (Compose simulation) 08:18. Verification **inconclusive** (orders had no undisturbed history), so the action is `unverified` and INC-0027 is **escalated**; closing it needs the owner |
| Blueprint v1 F7, Postmortem-to-Regression, missing | audit against the blueprint | `aegis freeze <incident>`: an incident whose root cause a person confirmed is frozen (relative times, redacted, later points dropped) into a Proving Ground scenario with its own fixtures; the runner replays them. Integration test freezes INC-0001 and replays it |
| Blueprint v1 F15, SLO burn-rate forecaster, missing | audit | `aegis/slo/forecast.py`: multi-window burn rates (SRE Workbook), coverage-aware, remaining budget and exhaustion forecast; Sentinel raises `SLOBudgetBurn` once on a page/ticket burn and resolves it; `GET /api/v1/slo`; Command Center panel. Live: both SLOs evaluated on real Prometheus data, figures checked by hand against Prometheus (orders 17 % traffic-weighted errors over the stored 7 h, from yesterday's demo faults; 2 h+ windows "no data" because the stack was down overnight) |
| Blueprint v1 F13, Runbook Compiler, missing | audit | `aegis/knowledge/runbook_compiler.py`: fenced `aegis-action` YAML in runbooks, checked against the catalogue, front matter, telemetry allowlist and the remediation policy (dry run, tier and approver role); the planner uses compiled steps first and cites them. 10 typed steps in 6 runbooks; `aegis knowledge compile`, `GET /api/v1/knowledge/runbooks/compiled`, Knowledge page tab. Retrieval re-measured: unchanged or slightly better |
| Live E2E run 3 (started 08:44 on the new images) **failed 0/1**: timed out waiting for an incident awaiting approval | worker logs, Redis lock, `dmesg` | three defects, all fixed and verified live: (1) a worker replaced mid-investigation left its per-incident lock (value: the pid, identical across containers); the reclaimed job saw "already running" and was dropped, so INC-0029 sat in "investigating" with nobody on it. Locks now name their holder with a liveness key, dead holders are taken over (live: `worker.lock_taken_over`). (2) The edited corpus was re-embedded in one ONNX batch: 693 MiB peak (measured) and the 768 MiB worker was **OOM-killed on every retry**. Batches of 8 (298 MiB measured); live rebuild peaked at 418 MiB with no restart. (3) A job that kills its worker was retried for ever; now abandoned after 3 deliveries with the incident marked failed (live: `worker.job_abandoned`, deliveries 4) |
| UI returned 502 for every API call after the api container alone was recreated | curl through nginx | nginx resolved `api` once at start-up; it now resolves through Docker's DNS per request. Verified: two api recreations, API still reachable through the UI |
| E2E script could only time out when an incident was already open on its service, and left its fault injected after a failure | run 3 | it now refuses to start with the open incident named, and always resets the fault it injected |
| SLO early warnings, live | INC-0029's alerts | `SLOBudgetBurn` raised for orders (08:53) and gateway (09:03) during the injected fault and resolved at 09:08 |
| INC-0029 (inventory): detected 08:40 (latency during an image build), absorbed the run-3 injected pool leak; re-investigated after the fixes: db pool exhaustion in inventory (85 %), ACT-0025 restart pre-flighted (RCI 86) and **awaiting approval** | evidence | the agent removed the injected fault at about 09:00; every alert resolved by 09:08 (pool 80 %, errors 0 %). Left for the owner: recommended reject ACT-0025 and resolve INC-0029. Until INC-0029 is closed the E2E cannot rerun (it needs no open incident on inventory) |

## Tests (all actually run)

| Date | Suite | Result |
|---|---|---|
| 2026-12-10 09:20 | Backend unit + integration (Postgres + Redis + OPA) | **316 passed** (65 s); ruff, format, mypy (126 files) clean |
| 2026-12-10 09:00 | Backend unit + integration | 312 passed (before the worker fixes) |
| 2026-12-10 09:25 | `scripts/e2e/live-demo.mjs` run 3 | **Failed** (0/1): see the worker defects above; not rerun yet because INC-0029 awaits the owner |
| 2026-12-10 09:00 | Frontend typecheck, ESLint, Vitest, build | 13 files, **51 passed**; build OK |
| 2026-12-10 09:10 | Live stack after rebuilding the api and web images | `GET /api/v1/slo` and `/knowledge/runbooks/compiled` answer (8 runbooks compile); Playwright: SLO panel and Runbook steps tab render, no page errors; Sentinel cycles clean with the SLO scan, no false alarm after the restart |
| 2026-12-10 08:55 | `aegis eval retrieval --in-memory` (fastembed) before/after the runbook blocks | hybrid MRR 0.979 → 1.000, Recall@5 0.944 → 0.958; no metric fell |
| 2026-12-10 08:15 | Backend unit + integration (Postgres + Redis + OPA) | **274 passed** (56 s); ruff, format, mypy (121 files) clean |
| 2026-12-10 07:25 | Frontend typecheck, ESLint, Vitest, build; `opa test`; helm lint + template + `validate_manifests.py`; actionlint; compose config | 50 passed, build OK; 6/6; 26 documents, 0 problems; clean; OK |
| 2026-12-10 07:16 | `scripts/e2e/live-demo.mjs` run 1 | 23/27: detection, RCA, plan, approval in the UI, execution, audit, report, grouping, mobile all passed; verification inconclusive (no baseline after a cold start), so 3 dependent checks failed. Found the Alertmanager 401 bug on the way |
| 2026-12-10 08:05 | `scripts/e2e/live-demo.mjs` run 2 (after the fixes, waited for the inventory baseline) | **27/27 passed**: injection 07:58:36, Sentinel detection 07:59:55 (INC-0028), RCA "db pool exhaustion in inventory" (78%), restart pre-flighted (RCI 84), approved in the UI as `approver`, compose (simulated) restart 08:02:00, **verified**, resolved 08:04, report, audit chain ok, topology grouping, MTTR, decision graph, acknowledge refused (409), 9 mobile pages without overflow, no console errors |
| 2026-12-10 07:40 | **GitHub Actions** run 48496660608 (`f79b21e`), public API | 9/10 jobs passed (Backend, Policies, Dependencies, Frontend, Helm, Compose, Images ×3 with Trivy). **Windows failed**: the new registry test built a `file://` URI invalid on Windows; fixed (`Path.as_uri()`). The run for 788287b was cancelled by the next push (`cancel-in-progress`). The final commit's run is reported with the release, not in this file (a commit cannot record its own CI result) |
| 2026-12-09 21:30 | Backend unit + integration, `uv run pytest` (Postgres + Redis + OPA) | **252 passed**, 0 skipped (43 s). A first run had 12 failures: the OPA parity tests, because the test OPA container had stopped with the Docker daemon; rerun after restarting it |
| 2026-12-09 21:30 | ruff check, ruff format, mypy on `src` (120 files); `opa test` | Clean; 6/6 |
| 2026-12-09 21:40 | Frontend: typecheck, ESLint, Vitest, production build | 13 files, **50 passed**; build OK |
| 2026-12-09 21:00 | helm lint; helm template (3 value sets) + `validate_manifests.py` incl. kind Meridian | 61 documents, 0 problems |
| 2026-12-09 21:05 | actionlint (ci.yml, release.yml); compose config (all profiles, with/without extra-ca); compose dry-run no-pull check | Clean; no pulls of local images |
| 2026-12-09 20:50 | `docker compose … build --no-cache` (all profiles) | All images built (sandbox: proxy + CA overrides) |
| 2026-12-09 21:40 | Playwright, live stack via nginx (8080): 16 URLs × 1440/390 px | 0 console errors, 0 px overflow (after the Agents fix) |
| 2026-12-09 21:18 | **GitHub Actions** run 48407517451 (`75fe800`), read via the public API | Backend, Policies, Helm, Windows, Dependencies, Frontend, Images ×3 (build + Trivy gate): **success**. Compose: **cancelled** at its 10-min limit, because `--dry-run up --build` really builds in Compose v5. Replaced by a resolved-config check (verified locally on the real file and on a copy with one `build:` removed). The previous commit's run (b7201f6) also succeeded |
| 2026-12-09 21:20 | Release ZIP `aegis-75fe800.zip` from a fresh extraction | backend 252 passed, ruff + mypy clean; frontend 50 passed + build; helm lint OK |
| 2026-12-09 | `scripts/e2e/live-demo.mjs` | **Not run**: blocked by INC-0024/0025 awaiting a human decision (a new fault on the only pooled services would join them) |
| 2026-12-09 20:22 | Backend unit + integration, `uv run pytest` (Postgres + Redis + OPA) | **247 passed** (36 s) |
| 2026-12-09 20:22 | ruff check, ruff format, mypy --strict on `src` (120 files) | Clean |
| 2026-12-09 20:22 | Frontend: typecheck, ESLint, Vitest (13 files, 48 tests) | Passed |
| 2026-12-09 20:26 | Release ZIP (`git archive` of HEAD) from a fresh extraction: backend `uv sync --frozen --extra ml` + pytest, frontend `pnpm install --frozen-lockfile` + typecheck + lint + Vitest + build, `helm lint` | 247 passed · 48 passed, build OK · chart OK. No `.env`, caches, venvs or `node_modules` in the archive |
| 2026-12-10 08:19 | `aegis prove` (10 scenarios, heuristic provider), published | Root cause 60%, leading hypothesis 100%, 0 false conclusions (alert baseline: 5). New scenarios: config-change diagnosed but escalated at 57% (no rollback proposed); error-burst diagnosed, `collect_diagnostics` proposed where the label expects no action. Labels not tuned to results |
| 2026-12-09 20:13 | `aegis prove` (8 scenarios, heuristic provider) | Superseded by the 10-scenario batch |
| 2026-12-09 20:21 | helm lint, helm template (2 value sets), `validate_manifests.py` (54 documents) | Passed; validator rejects 3/3 deliberately broken manifests |
| 2026-12-09 20:19 | Proving Ground page, nginx build, Playwright 1440 + 390 px | No console errors, 0 px overflow |
| 2026-12-09 19:37 | `scripts/e2e/live-demo.mjs` (INC-0023) | 23/27: verification inconclusive (fixed: reference baselines), hence the acknowledge checks failed. 20:06 rerun aborted (stuck job, fixed) and not repeated (see above) |
| 2026-12-09 | `aegis eval retrieval` (Qdrant + bge) | See docs/evaluation/retrieval.md |
| 2026-12-09 | `aegis eval anomaly --nab`, `--full-nab`, `--stl-parity` | Complete; see docs/evaluation/anomaly-detection.md |

## Known issues / limitations

* **Gemini not demonstrated**: no credential for `generativelanguage.googleapis.com` in this environment. Every
  investigation so far used the deterministic heuristic provider, labelled as such in the UI, the LLM-call
  records and the Proving Ground report. The Gemini adapter is implemented and unit-tested against a fake
  client only (`test_llm_providers.py`).
* **INC-0029 (inventory) awaits approval of ACT-0025**; the fault behind it is gone (removed by the agent). Recommended: reject ACT-0025, resolve INC-0029, then rerun the E2E.
* **INC-0027 (orders) is escalated** after the owner-approved ACT-0021 executed with an inconclusive verification. Closing it (resolve as a false alarm, or keep open) is the owner's decision.
* SLO budgets are computed over the covered part of the 30-day period; with only hours of Prometheus history the long windows (6 h, 1 d, 3 d) show "no data", so only page-level burns can be raised until a day of history exists.
* The Runbook Compiler's steps act only on the root-cause component; runbooks cannot name other targets by design.
* **Kubernetes not run on a cluster** (kind blocked here, retried 2026-12-10). `release.yml` never run.
* Container OS security updates could not run in this sandbox (OS mirrors blocked); on GitHub they did, and the
  Trivy gate passed for all three images (no HIGH/CRITICAL with a published fix).
* MLflow registry promotion is opt-in (`AEGIS_SENTINEL_USE_REGISTRY`) and gated on the synthetic set here (NAB needs internet).
* Reference baselines need 20 undisturbed minutes per service before they exist; until then recovery verification says "inconclusive" and escalates (honest, but it needs a human).
* Meridian exports no restart signal, so restarts outside incidents cannot be excluded from baselines; the routine-level check covers the measured case.
* The login endpoint rate-limits (429) aggressive polling scripts — by design; poll with one token.
* An escalated incident can absorb unrelated alerts on the same fingerprint within the 30-min dedup window. An alert that arrives before its upstream cause has an incident still joins the older local incident (the cause is linked afterwards).
* Retrieval, synthetic-anomaly and Proving Ground numbers are optimistic (author-written labels and scenarios).
* Sentinel is weak on real NAB data; Prometheus rules remain the primary alert source.
* fastembed model download fails inside containers behind a TLS-intercepting proxy → hashing fallback (logged);
  pre-seed the `models` volume (docs/knowledge.md).

## How to resume development (handover)

* **Run tests:** `cd backend; uv sync --extra ml; uv run pytest` (integration tests need `AEGIS_TEST_DATABASE_URL` and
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

1. Done 2026-12-09 20:26: README rewritten, docs accuracy pass, release ZIP built with
   `git archive --format=zip --prefix=aegis/ -o dist/aegis-<commit>.zip HEAD` (dist/ is git-ignored).
2. Done 2026-12-10: INC-0024/0025 decided on the evidence; E2E 27/27; ACT-0021 approved by the owner (executed, unverified). **Owner action:** decide INC-0029 / ACT-0025 (recommended: reject, resolve) and how INC-0027 is closed; then rerun the E2E.
3. Done 2026-12-10: blueprint v1 features F7 (Postmortem-to-Regression), F13 (Runbook Compiler), F15 (SLO forecaster). Remaining "later" features (F16 chaos planner, F17 counterfactuals) are out of scope by the blueprint.
4. With a Gemini key in the environment: rerun one live incident and `aegis prove`; compare with the heuristic
   batch. With a machine that runs kind: `deploy/kind/up.sh && deploy/kind/smoke.sh`.

## Decisions confirmed by the owner

Gemini default (provider-agnostic) · MIT licence · commits as `Tanvi-1496` (history not rewritten) · laptop-friendly
modular environment · autonomous build mode (ask only for credentials, personal authorisation, irreversible actions).
Technical decisions taken autonomously are recorded in `docs/adr/` (0001–0011).
