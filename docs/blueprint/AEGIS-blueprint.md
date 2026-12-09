# AEGIS — Product & Architecture Blueprint (Phases 0–1)

> **Autonomous AI Incident Intelligence & Response Platform**
> *From infrastructure anomalies to intelligent, evidence-backed resolution.*

| | |
|---|---|
| Document status | Phase 0 (discovery) and Phase 1 (architecture) — **draft for review** |
| Spelling | British English (project default) |
| Code written so far | None. This document precedes all implementation. |
| Claims policy | No performance figure appears in this project until it has been measured and the measurement is reproducible. Competitor descriptions are based on public product material and must be re-checked before being quoted externally. |

---

## Contents

1. [Product vision and refined definition](#1-product-vision-and-refined-definition)
2. [Competitive landscape and differentiation](#2-competitive-landscape-and-differentiation)
3. [Innovative features (17 proposals)](#3-innovative-features)
4. [Final recommended feature set](#4-final-recommended-feature-set)
5. [Complete architecture](#5-complete-architecture)
6. [Final technology stack](#6-final-technology-stack)
7. [Frontend design direction and brand](#7-frontend-design-direction-and-brand)
8. [Implementation roadmap](#8-implementation-roadmap)
9. [Technical risks and mitigations](#9-technical-risks-and-mitigations)
10. [Timeline and resource requirements](#10-timeline-and-resource-requirements)

---

## 1. Product vision and refined definition

### 1.1 The problem, stated honestly

When an incident fires, an on-call engineer spends most of the first 30 minutes not *fixing* but *establishing facts*: which service, since when, what changed, which signal is a cause and which is a symptom. Existing tools have become good at **routing** alerts and **summarising** them. They are far weaker at producing a conclusion an experienced SRE can *check* — and almost none tell you how often their conclusions are right.

### 1.2 Refined product definition

**AEGIS is a proof-carrying incident responder.** Every conclusion it reaches is attached to evidence that can be re-executed (a PromQL query, a LogQL query, a trace ID, a Kubernetes object revision), every hypothesis is actively *attacked* before it is presented, every action passes a deterministic policy gate, and the whole system is continuously scored against incidents whose true root cause is known.

Three commitments define the product:

| Commitment | What it means in practice |
|---|---|
| **Show the proof** | No claim without an evidence item. Evidence items store the exact query, time window and a SHA-256 digest of the result, and can be replayed from the UI. |
| **Try to be wrong** | The Verification Agent designs *falsification tests* — queries whose result would disprove a hypothesis — and a deterministic runner executes them. Hypotheses that fail are shown as refuted, not hidden. |
| **Act within guard-rails** | LLMs *propose* typed actions. A separate least-privilege service validates them against schemas and policy-as-code, simulates them, waits for human approval where required, executes, verifies and can roll back. |

### 1.3 Signature feature: the Hypothesis Tribunal

Ordinary AIOps tools narrate a single root cause. AEGIS convenes a **Tribunal**: the RCA Agent brings several ranked hypotheses; the Verification Agent acts as prosecutor, generating falsification tests for each; a deterministic runner executes them against live telemetry; confidence is updated from the outcomes; the surviving hypothesis is presented with its full record — supporting evidence, contradicting evidence, tests survived and tests failed. The UI makes this visible as a courtroom-style docket rather than a chat transcript.

This is the feature that distinguishes AEGIS. It is grounded in a real engineering idea (confirmation bias is the classic failure mode of both human and LLM troubleshooting) and it is *measurable*: we can compare RCA accuracy with and without the Tribunal on the same ground-truth scenarios.

### 1.4 Who it is for

* **On-call SRE / platform engineer** — wants the facts fast and wants to verify them.
* **Incident commander** — wants status, impact and a safe recommended action.
* **Engineering leadership** — wants MTTD/MTTA/MTTR, recurrence and evidence that automation is safe.

### 1.5 Explicit non-goals (scope control)

* Not an on-call paging/rota product (integrate with one instead).
* Not a general chatbot over infrastructure.
* Not unrestricted autonomy: AEGIS never runs arbitrary commands, and destructive actions are blocked by default.
* Not multi-cloud in the MVP: one Kubernetes cluster (kind locally; optional managed cluster).

### 1.6 Challenges to the original brief

Decisions where this blueprint deliberately departs from, or sharpens, the brief:

1. **Correlation is not an LLM agent.** Temporal alignment, topology traversal and change correlation are deterministic algorithms; dressing them up as an "agent" would add cost and nondeterminism and remove testability. The *Correlation Engine* is a deterministic graph node. The eight LLM-backed agents stay, each with a job that genuinely needs language reasoning or judgement.
2. **Anomaly detection never uses an LLM.** It lives in a separate service (*Sentinel*) with statistical and ML models, tracked in MLflow, and is benchmarked separately.
3. **Neo4j is not in the MVP.** The topology has tens to low hundreds of nodes; an in-process NetworkX graph persisted to PostgreSQL is simpler and fast enough. The graph is behind an interface so Neo4j can be added later if there is a measured need (see [ADR-0004](../adr/0004-topology-graph-store.md)).
4. **Promtail is replaced by Grafana Alloy.** Promtail reached end of life on 2 March 2026 and Grafana directs users to Alloy; starting a new project on an unmaintained agent would be a poor engineering signal (see [ADR-0005](../adr/0005-alloy-over-promtail.md)).
5. **Server-Sent Events instead of WebSockets.** The live UI is a one-way stream; approvals are ordinary authenticated POSTs. SSE is simpler, proxy-friendly and reconnects automatically (see [ADR-0003](../adr/0003-sse-for-realtime.md)).
6. **Evaluation is a product feature, not an afterthought.** The *Proving Ground* (chaos scenarios with ground-truth labels) is built alongside the agents, not at the end.
7. **Logs are treated as hostile input.** Anyone who can make a service log a string can attempt prompt injection. This shapes the security model (section 5.9).

---

## 2. Competitive landscape and differentiation

> Based on publicly available product material as of late 2026. Capabilities change quickly; treat this as a positioning map, not a feature audit, and re-verify before citing.

### 2.1 Landscape

| Category | Examples | Typical strengths | Typical limitations (opportunity for AEGIS) |
|---|---|---|---|
| Full-stack observability with AI | Datadog (Watchdog, Bits AI), Dynatrace (Davis AI), New Relic AI | Deep telemetry; topology-aware causal analysis (Dynatrace's Smartscape is the strongest example) | Closed ecosystems and vendor lock-in; reasoning rarely exposed as re-runnable evidence; little public, reproducible RCA accuracy data |
| Event correlation / AIOps | PagerDuty AIOps, BigPanda, Moogsoft (now part of Dell) | Alert noise reduction, deduplication, routing | Correlation stops short of root cause; remediation is usually workflow automation rather than evidence-driven |
| Incident management with AI | incident.io, Rootly, FireHydrant | Excellent coordination, timelines, AI summaries and postmortem drafts | Summaries describe what humans said and did, rather than independently investigating telemetry |
| Kubernetes troubleshooting | Komodor, k8sgpt (CNCF Sandbox), HolmesGPT (Robusta; CNCF Sandbox) | Practical K8s analysers; open-source agentic investigation with tool sets | Mostly single-agent and read-only; limited governed remediation; limited verification of their own conclusions |
| "AI SRE" start-ups | Resolve AI, Cleric, Traversal and others | Ambitious autonomous investigation | Proprietary; evaluation methodology mostly not public |

### 2.2 Gaps AEGIS targets

| # | Gap | AEGIS answer |
|---|---|---|
| G1 | Conclusions are narratives, not checkable proofs | Evidence Ledger: every claim cites re-executable, digest-stamped evidence |
| G2 | Single-hypothesis reasoning → confirmation bias | Hypothesis Tribunal with deterministic falsification tests |
| G3 | Accuracy is asserted, not measured | Proving Ground: ground-truth chaos scenarios, top-1/top-3 RCA accuracy, calibration curves, regression-tested in CI |
| G4 | Autonomy is either absent or ungoverned | Policy-as-code (OPA), risk tiers, pre-flight simulation, TOCTOU-safe execution, tamper-evident audit |
| G5 | "Learning" from unverified AI output poisons future answers | Validated SRE Memory: only human-confirmed resolutions are remembered |
| G6 | LLM cost per incident is invisible | Investigation Budget Governor: per-severity token budgets, model routing, cost per incident reported |

---

## 3. Innovative features

Scored 1–5 on **U**niqueness, **F**easibility (for a single developer within the timeline) and engineering **V**alue. *Score = U + F + V*. Ties broken by value.

| Rank | Feature | U | F | V | Score | Decision |
|---|---|---|---|---|---|---|
| 1 | Evidence Ledger | 5 | 5 | 5 | 15 | **MVP** |
| 2 | Hypothesis Tribunal / Falsification Engine (signature) | 5 | 4 | 5 | 14 | **MVP** |
| 3 | Proving Ground (ground-truth chaos evaluation) | 4 | 4 | 5 | 13 | **MVP** |
| 4 | Change Intelligence | 4 | 4 | 5 | 13 | **MVP** |
| 5 | Remediation Confidence Index | 4 | 5 | 4 | 13 | **MVP** |
| 6 | Investigation Budget Governor | 3 | 5 | 5 | 13 | **MVP** |
| 7 | Postmortem-to-Regression | 5 | 4 | 4 | 13 | **v1** |
| 8 | Pre-flight Simulator (What-If) | 4 | 4 | 4 | 12 | **MVP** (scoped) |
| 9 | Explainable Agent Decision Graph | 3 | 5 | 4 | 12 | **MVP** |
| 10 | Blast-Radius Explorer | 3 | 5 | 4 | 12 | **MVP** |
| 11 | Validated SRE Memory | 4 | 4 | 4 | 12 | **v1** |
| 12 | Incident Replay Studio (checkpoint time-travel) | 4 | 4 | 4 | 12 | **v1** |
| 13 | Runbook Compiler | 4 | 4 | 4 | 12 | **v1** |
| 14 | Operator Dissent & Calibration Loop | 3 | 5 | 4 | 12 | **MVP** (small) |
| 15 | SLO Burn-Rate Forecaster (predictive prevention) | 3 | 4 | 4 | 11 | **v1** |
| 16 | Chaos Experiment Planner | 4 | 3 | 3 | 10 | Later |
| 17 | Counterfactual Analyser | 5 | 2 | 3 | 10 | Later (stretch) |

**MVP** = required for the first complete demo. **v1** = built within the roadmap after MVP. **Later** = documented, built only if time allows.

### 3.1 Feature details

#### F1 — Evidence Ledger *(MVP)*
* **Uniqueness:** Turns AI output into something auditable. Most tools show a chart next to a paragraph; AEGIS shows the exact query that produced the chart and lets you re-run it.
* **How it works:** Every tool call that returns data creates an `EvidenceItem {id, kind, source, query, window, params, result_digest, summary, captured_at}`. Agents may only cite evidence by ID; structured-output validation rejects any hypothesis whose citations do not exist. "Replay" re-executes the query and compares digests (changed data is flagged, not hidden).
* **AI concepts:** grounded generation, citation enforcement, hallucination mitigation through schema validation.
* **Implementation:** Pydantic models; a tool wrapper that persists evidence; a validator in the RCA node; a UI drawer.
* **Value to SREs:** trust; faster review; postmortems that reference real data.

#### F2 — Hypothesis Tribunal / Falsification Engine *(MVP, signature)*
* **Uniqueness:** Explicit Popperian verification. The system tries to disprove itself before advising you.
* **How it works:** For each hypothesis, the Verification Agent emits `FalsificationTest {hypothesis_id, query_kind, query, expectation, rationale}` — e.g. *"If the 14:02 deployment of `orders` caused the 5xx spike, pods still running the previous ReplicaSet should show a normal error rate."* A deterministic runner executes the queries (LLMs never execute anything), evaluates the expectation with a typed comparator (threshold, ratio, statistical test), and returns pass/fail/inconclusive. Confidence is updated with a transparent, documented rule (log-odds update per test outcome, weights set per test type and calibrated on the Proving Ground). Refuted hypotheses remain visible.
* **AI concepts:** multi-agent debate, adversarial verification, tool calling, confidence calibration.
* **Implementation:** LangGraph node pair (verify → run tests → update), typed comparator library, calibration study in Phase 12.
* **Value:** fewer confident-but-wrong answers; reasoning that experienced engineers recognise as rigorous.

#### F3 — Proving Ground *(MVP)*
* **Uniqueness:** Accuracy is measured continuously against known truth, and reported in the product.
* **How it works:** Each chaos scenario (`scenarios/<id>/scenario.yaml`) declares the fault to inject, how to revert it, and ground truth: root-cause component, fault class and acceptable actions. A runner injects, waits for detection, lets AEGIS investigate, then scores detection latency, top-1/top-3 RCA, evidence coverage, action correctness and policy violations. Results go to MLflow and the Analytics page.
* **AI concepts:** agent evaluation, benchmark design, ablations (baseline vs single-agent vs multi-agent vs multi-agent + Tribunal).
* **Value:** honest numbers for the README and interviews; regression protection for prompts and models.

#### F4 — Change Intelligence *(MVP)*
* **How it works:** A change feed built from Kubernetes ReplicaSet revisions, ConfigMap/Secret metadata changes (values are never read), HPA events and image changes. For each change near an incident, a before/after comparison per key metric uses a Mann-Whitney U test on equal windows, with the effect size reported, plus a change-risk score (size of diff, time proximity, topological distance to the symptom).
* **AI concepts:** change correlation; the LLM explains, statistics decide.
* **Value:** "what changed?" is the first question in most incidents.

#### F5 — Remediation Confidence Index (RCI) *(MVP)*
* **How it works:** `RCI = E × H × (1 − R) × B`, where *E* is evidence strength of the surviving hypothesis (post-Tribunal confidence), *H* is the historical success rate of this action for this fault class (Beta-Binomial posterior mean, so a new action starts uncertain rather than at 100 %), *R* is the policy risk score and *B* a blast-radius penalty. The UI shows the decomposition, never just the number.
* **Value:** a single, explainable signal for "should I approve this?".

#### F6 — Investigation Budget Governor *(MVP)*
* **How it works:** Each severity has token and wall-clock budgets. Model routing sends triage and summarisation to a small model and RCA/verification to a stronger one, with fallback on error or rate limit. Context is compacted (evidence summaries rather than raw logs). Cost per incident is recorded from provider usage metadata.
* **Value:** predictable cost; a credible answer to "what does this cost to run?"

#### F7 — Postmortem-to-Regression *(v1)*
* **How it works:** When an incident is resolved and its root cause confirmed by a human, AEGIS freezes the evidence (query results) into a fixture. The Proving Ground can replay that incident offline against a stub telemetry backend, so every real incident becomes a regression test for future prompt or model changes.
* **Value:** the evaluation set grows from real operations, not only synthetic chaos.

#### F8 — Pre-flight Simulator *(MVP, scoped)*
* **How it works:** Before an action is approvable, Warden runs (a) a Kubernetes **server-side dry-run** of the exact patch, (b) policy evaluation, (c) capacity checks (e.g. scaling to N replicas against node allocatable resources and namespace quota), and (d) a diff view (for rollbacks: image, environment variable *names* and resource changes between revisions). Results are attached to the approval card.
* **Honest limit:** this simulates *admissibility and capacity*, not the future behaviour of the system. Predictions of effect come only from historical outcomes and are labelled as estimates.

#### F9 — Explainable Agent Decision Graph *(MVP)*
* Renders the run as a DAG: agent steps → tool calls → evidence → hypotheses → tests → actions, from LangGraph checkpoints and the evidence table. Click any node to see inputs, outputs, tokens and latency.

#### F10 — Blast-Radius Explorer *(MVP)*
* Topology built from the Kubernetes API (Deployments → ReplicaSets → Pods → Nodes; Services) plus call edges from OpenTelemetry span metrics (service graph). Upstream/downstream impact by weighted traversal (edge weight = request rate share), with the affected SLOs highlighted.

#### F11 — Validated SRE Memory *(v1)*
* Incident fingerprints (service, fault class, symptom vector, key log templates) are embedded and stored in Qdrant **only after a human confirms** the root cause and resolution. Retrieval supplies "similar past incidents" with provenance. This prevents the system from learning from its own mistakes (memory poisoning).

#### F12 — Incident Replay Studio *(v1)*
* Scrub through an incident: the telemetry window, the timeline and the LangGraph checkpoint history in sync, so you can see what each agent knew at each moment. Uses LangGraph's checkpoint history (time-travel) rather than a bespoke recorder.

#### F13 — Runbook Compiler *(v1)*
* Runbooks are Markdown with fenced `aegis-action` blocks (YAML). A compiler validates them against the action catalogue and policy, producing typed plans that the remediation engine can execute step by step with approval gates. Prose remains readable for humans and retrievable by RAG.

#### F14 — Operator Dissent & Calibration Loop *(MVP, small)*
* Operators can mark a hypothesis wrong or an action inappropriate, with a reason. Dissent feeds calibration plots (confidence vs observed accuracy) and the Proving Ground backlog.

#### F15 — SLO Burn-Rate Forecaster *(v1)*
* Multi-window, multi-burn-rate SLO alerts (the method described in Google's *SRE Workbook*) plus a forecast of time-to-budget-exhaustion. Creates **pre-incidents** (early warnings) that AEGIS can investigate before users notice.

#### F16 — Chaos Experiment Planner *(later)*
* Suggests chaos experiments where RCA confidence was low or recurrence high; outputs Chaos Mesh manifests in dry-run form only, for a human to run.

#### F17 — Counterfactual Analyser *(later, stretch)*
* "What if we had rolled back instead of scaling?" Only possible as an estimate from historical outcomes of similar incidents; risky to overclaim, so deferred and, if built, labelled as speculative.

---

## 4. Final recommended feature set

### 4.1 MVP (the first complete, demonstrable product)

* Alert ingestion from Alertmanager, normalisation, fingerprint deduplication, grouping.
* Incident lifecycle state machine with timeline, ownership, MTTD/MTTA/MTTR.
* LangGraph orchestration with 8 agents + deterministic Correlation Engine, parallel investigation, checkpoints, retries, timeouts and human-in-the-loop interrupts.
* Evidence Ledger, Hypothesis Tribunal, Remediation Confidence Index.
* Change Intelligence and Blast-Radius Explorer.
* Sentinel anomaly detection (statistical baselines + Isolation Forest + change-point), MLflow-tracked.
* RAG over runbooks, postmortems and documentation: hybrid retrieval (dense + BM25 sparse in Qdrant), cross-encoder reranking, metadata filters, citations, retrieval evaluation.
* Remediation engine (Warden) with action catalogue, OPA policies, risk tiers, pre-flight simulation, approvals, execution, recovery verification, rollback, hash-chained audit log.
* Proving Ground with ≥ 10 failure scenarios and ablation comparisons.
* Investigation Budget Governor and LLM observability.
* Frontend: all 13 pages, real backend data, clearly labelled simulated scenarios.

### 4.2 v1 (after MVP, within the roadmap)
Postmortem-to-Regression, Validated SRE Memory, Incident Replay Studio, Runbook Compiler, SLO Burn-Rate Forecaster.

### 4.3 Later
Chaos Experiment Planner, Counterfactual Analyser, Neo4j backend, multi-cluster.

---

## 5. Complete architecture

### 5.1 High-level architecture

```mermaid
flowchart LR
  subgraph Client["Client tier"]
    WEB["AEGIS Web<br/>React + TypeScript"]
  end

  subgraph API["API tier — aegis-api (FastAPI)"]
    REST["REST + OpenAPI"]
    SSE["SSE stream"]
    AUTH["AuthN / AuthZ<br/>JWT + RBAC"]
    ING["Alert ingestion<br/>webhook"]
  end

  subgraph ORCH["Orchestration tier — aegis-worker"]
    LG["LangGraph runtime"]
    AG["8 LLM agents"]
    CE["Correlation Engine<br/>(deterministic)"]
    FR["Falsification Runner<br/>(deterministic)"]
    GOV["Budget Governor<br/>+ model router"]
  end

  subgraph AI["AI services"]
    LLM["LLM providers<br/>Gemini / Claude / OpenAI / Ollama"]
    RAG["Knowledge service<br/>hybrid retrieval + reranker"]
    SEN["Sentinel<br/>anomaly detection"]
  end

  subgraph OBS["Observability tier"]
    PROM["Prometheus"]
    AM["Alertmanager"]
    LOKI["Loki"]
    JAE["Jaeger"]
    OTEL["OTel Collector"]
    ALLOY["Grafana Alloy"]
    GRAF["Grafana"]
  end

  subgraph DATA["Data tier"]
    PG[("PostgreSQL<br/>incidents, evidence,<br/>audit, checkpoints")]
    RD[("Redis<br/>streams, cache,<br/>rate limits")]
    QD[("Qdrant<br/>dense + sparse vectors")]
    MLF[("MLflow<br/>models, eval runs")]
  end

  subgraph EXEC["Execution boundary"]
    WAR["Warden<br/>action executor"]
    OPA["OPA<br/>policy engine"]
  end

  subgraph K8S["Kubernetes cluster"]
    APP["Meridian demo services"]
    KAPI["Kubernetes API"]
  end

  WEB -->|HTTPS REST| REST
  SSE -->|text/event-stream| WEB
  AM -->|webhook| ING
  ING --> RD
  RD -->|consumer group| LG
  LG --> AG & CE & FR & GOV
  GOV --> LLM
  AG -->|read-only tools| PROM & LOKI & JAE & KAPI
  AG --> RAG --> QD
  SEN -->|query| PROM
  SEN -->|anomaly events| RD
  LG -->|checkpoints| PG
  REST --> PG
  LG -->|events| RD --> SSE
  LG -->|ActionProposal| WAR
  WAR --> OPA
  WAR -->|scoped ServiceAccount| KAPI
  APP --> OTEL --> PROM & JAE
  APP -->|stdout| ALLOY --> LOKI
  PROM --> AM
  GRAF --> PROM & LOKI & JAE
  SEN --> MLF
```

**Tier responsibilities and communication**

| Tier | Component | Responsibility | Talks to (protocol) |
|---|---|---|---|
| Client | `aegis-web` | 13-page SPA | `aegis-api` over HTTPS (REST) and SSE |
| API | `aegis-api` | Auth, REST resources, alert webhook, SSE fan-out, approvals | PostgreSQL (SQLAlchemy async), Redis (Streams, pub/sub) |
| Orchestration | `aegis-worker` | Runs LangGraph graphs, agents, Correlation Engine, Falsification Runner | Redis Streams (consumer group), PostgreSQL (checkpointer), LLM APIs (HTTPS), telemetry backends (HTTP APIs), Warden (internal HTTP + mTLS in K8s) |
| AI services | `knowledge` module | Ingestion, chunking, embeddings, hybrid search, reranking | Qdrant (gRPC/HTTP) |
| AI services | `sentinel` | Anomaly detection on Prometheus series | Prometheus HTTP API, Redis Streams, MLflow |
| Execution | `warden` | The **only** component with write access to Kubernetes | OPA (HTTP), Kubernetes API (scoped ServiceAccount), PostgreSQL (audit) |
| Observability | Prometheus, Alertmanager, Loki, Alloy, OTel Collector, Jaeger, Grafana | Collect and store metrics, logs and traces | Standard protocols (scrape, OTLP, Loki push) |
| Data | PostgreSQL, Redis, Qdrant, MLflow | State, events, vectors, experiments | — |

### 5.2 Data ingestion architecture

```mermaid
flowchart TB
  subgraph Sources["Telemetry sources"]
    SVC["Meridian services<br/>OTel SDK (Python)"]
    KSM["kube-state-metrics"]
    NE["node-exporter"]
    CAD["cAdvisor / kubelet"]
    KEV["Kubernetes events &<br/>ReplicaSet revisions"]
  end

  subgraph Collect["Collection"]
    OC["OTel Collector<br/>traces + spanmetrics connector"]
    AL["Grafana Alloy<br/>pod log discovery"]
  end

  subgraph Store["Storage"]
    P["Prometheus<br/>(metrics, recording rules)"]
    L["Loki<br/>(logs)"]
    J["Jaeger<br/>(traces)"]
  end

  subgraph Detect["Detection"]
    R["Prometheus alert rules<br/>RED / USE / SLO burn-rate"]
    A["Alertmanager<br/>grouping + inhibition"]
    S["Sentinel<br/>statistical + ML detectors"]
  end

  subgraph AEGIS["AEGIS ingestion"]
    W["/v1/alerts/alertmanager<br/>webhook (HMAC-verified)"]
    N["Normaliser<br/>→ AlertEvent schema"]
    F["Fingerprint + dedup<br/>(Redis, TTL window)"]
    G["Grouper<br/>(topology-aware)"]
    Q[["Redis Stream<br/>incidents.events"]]
    CH["Change watcher<br/>→ change feed"]
  end

  SVC -->|OTLP gRPC| OC
  SVC -->|stdout JSON logs<br/>with trace_id| AL
  OC -->|span metrics| P
  OC -->|OTLP| J
  AL -->|push| L
  KSM & NE & CAD -->|scrape| P
  P --> R --> A -->|webhook| W
  S -->|PromQL| P
  S -->|anomaly AlertEvent| N
  W --> N --> F --> G --> Q
  KEV --> CH --> Q
```

Correlation keys carried end to end: `service.name`, `k8s.namespace`, `k8s.pod.name`, `trace_id` (in every log line), deployment revision, and timestamps (UTC, nanosecond in traces, millisecond elsewhere).

### 5.3 LangGraph multi-agent workflow

```mermaid
flowchart TD
  START([Alert batch]) --> TRIAGE["A · Triage Agent<br/>normalise, classify, severity, impact"]
  TRIAGE -->|duplicate of open incident| MERGE["Attach to existing incident"] --> END1([END])
  TRIAGE -->|suppressed / noise| SUPP["Mark suppressed"] --> END1
  TRIAGE -->|new incident| PLAN["Investigation planner<br/>(deterministic: picks tools per incident type)"]

  PLAN -->|Send| INFRA["B · Infrastructure Investigation Agent<br/>PromQL, K8s state, traces"]
  PLAN -->|Send| LOGS["C · Log Intelligence Agent<br/>LogQL, template mining"]
  PLAN -->|Send| DEPLOY["D · Deployment Correlation Agent<br/>change feed, before/after stats"]
  PLAN -->|Send| KB["Knowledge retrieval<br/>(RAG, deterministic)"]

  INFRA & LOGS & DEPLOY & KB --> JOIN["Join + evidence ledger commit"]
  JOIN --> CORR["Correlation Engine<br/>(deterministic: temporal, topology, change)"]
  CORR --> RCA["E · Root Cause Analysis Agent<br/>ranked hypotheses with cited evidence"]
  RCA --> VER["G · Verification Agent<br/>falsification tests"]
  VER --> RUN["Falsification Runner<br/>(deterministic execution)"]
  RUN --> DECIDE{"Top hypothesis<br/>confidence ≥ θ?"}
  DECIDE -->|no, rounds < 2| GAP["Evidence gap request"] --> PLAN
  DECIDE -->|no, rounds exhausted| ESC["Escalate to human<br/>with partial findings"] --> REPORT
  DECIDE -->|yes| REM["F · Remediation Planning Agent<br/>ranked ActionProposals"]
  REM --> VER2["G · Verification Agent<br/>action appropriateness check"]
  VER2 --> POL["Policy + pre-flight<br/>(Warden → OPA, dry-run)"]
  POL -->|LOW: read-only| EXEC["Execute via Warden"]
  POL -->|MEDIUM / HIGH| HITL[["interrupt():<br/>await human approval"]]
  POL -->|CRITICAL / denied| BLOCK["Blocked + recorded"] --> REPORT
  HITL -->|approved| EXEC
  HITL -->|rejected| REM
  HITL -->|timeout| ESC
  EXEC --> VERIFY["Recovery verification<br/>(SLO probes over window)"]
  VERIFY -->|recovered| REPORT["H · Incident Reporting Agent<br/>summary, timeline, postmortem draft"]
  VERIFY -->|not recovered| RB["Rollback action (if defined)"] --> REM
  REPORT --> END2([END])
```

**Orchestration mechanics**

| Concern | Mechanism |
|---|---|
| Shared state | A typed `IncidentState` (Pydantic) with reducer-annotated fields: `evidence` and `hypotheses` use append reducers so parallel branches merge safely. |
| Parallelism | LangGraph `Send` fan-out to investigation agents; each branch writes to its own key, joined before correlation. |
| Checkpoints | `PostgresSaver` checkpointer keyed by `thread_id = incident_id`. A crashed worker resumes from the last checkpoint. |
| Human-in-the-loop | `interrupt()` in the approval node; the API resumes the graph with `Command(resume=decision)` when an operator acts. |
| Retries | Per-node retry policy (exponential back-off with jitter) for transient tool and LLM errors; schema-validation failures get one *repair* retry with the validation error fed back. |
| Timeouts | Per-node and per-tool timeouts; per-incident wall-clock budget from the Budget Governor. |
| Loops | Evidence-gap loop bounded to 2 rounds; remediation re-plan bounded to 2 attempts. |
| Observability | Every node and LLM call emits OpenTelemetry spans following the GenAI semantic conventions (model, tokens, latency), exported to Jaeger — the system observes itself with the same stack it uses for others. |

**Agents, their tools and their limits**

| Agent | Uses an LLM for | Tools (all read-only) | Output schema |
|---|---|---|---|
| A · Triage | Classification of free-text alert annotations, impact summary | `get_service_topology`, `find_open_incidents`, `get_slo_status` | `TriageResult` |
| B · Infrastructure Investigation | Choosing follow-up queries from a vetted template library, interpreting results | `promql_query` (template + parameters only), `k8s_get` (pods, nodes, deployments, events), `trace_search` | `InvestigationFindings` |
| C · Log Intelligence | Summarising clustered log templates | `logql_query` (templated), `log_template_mine` (Drain3, deterministic), `log_anomaly_score` | `LogFindings` |
| D · Deployment Correlation | Explaining change relevance | `change_feed`, `revision_diff`, `before_after_test` | `ChangeFindings` |
| E · Root Cause Analysis | Hypothesis generation and ranking | none (reasons over evidence only) | `HypothesisSet` |
| F · Remediation Planning | Proposing actions from the catalogue | `action_catalogue`, `runbook_search`, `action_history` | `RemediationPlan` |
| G · Verification | Designing falsification tests; checking action appropriateness | `falsification_test_schema` | `VerificationReport` |
| H · Incident Reporting | Writing summaries and postmortems | `incident_timeline`, `evidence_get` | `IncidentReport` |

Agents **cannot** call Warden, cannot write to any data store except through the orchestrator, and receive no credentials. Query tools accept *templates with typed parameters* (e.g. `error_rate(service, window)`), not raw query strings, which removes query-injection and runaway-query risks.

### 5.4 Incident lifecycle

```mermaid
stateDiagram-v2
  [*] --> DETECTED
  DETECTED --> SUPPRESSED: duplicate / noise
  DETECTED --> TRIAGED
  TRIAGED --> INVESTIGATING
  INVESTIGATING --> ROOT_CAUSE_IDENTIFIED: confidence ≥ θ
  INVESTIGATING --> ESCALATED: budget or rounds exhausted
  INVESTIGATING --> FAILED: unrecoverable error
  ROOT_CAUSE_IDENTIFIED --> REMEDIATION_PROPOSED
  REMEDIATION_PROPOSED --> APPROVAL_PENDING: MEDIUM / HIGH risk
  REMEDIATION_PROPOSED --> EXECUTING: LOW risk (read-only)
  REMEDIATION_PROPOSED --> ESCALATED: CRITICAL / blocked
  APPROVAL_PENDING --> EXECUTING: approved
  APPROVAL_PENDING --> REMEDIATION_PROPOSED: rejected (re-plan)
  APPROVAL_PENDING --> ESCALATED: approval timeout
  EXECUTING --> VERIFYING
  EXECUTING --> FAILED: execution error
  VERIFYING --> RESOLVED: recovery confirmed
  VERIFYING --> REMEDIATION_PROPOSED: not recovered (rollback + re-plan)
  ESCALATED --> INVESTIGATING: human requests re-run
  ESCALATED --> RESOLVED: resolved manually
  FAILED --> INVESTIGATING: retry
  RESOLVED --> REOPENED: recurrence within window
  REOPENED --> INVESTIGATING
  SUPPRESSED --> [*]
  RESOLVED --> [*]
```

Transitions are enforced by a table-driven state machine in the backend (not by the UI and not by the LLM). Every transition writes an `incident_event` row and an audit record. `ACKNOWLEDGED` is recorded as an *event* (when a human first takes ownership), not a state, so MTTA can be measured without multiplying states.

Metric definitions (fixed now so they are measured consistently):
* **MTTD** = first `DETECTED` − fault start (fault start known only in Proving Ground scenarios; for organic incidents, the earliest anomalous sample found by Sentinel).
* **MTTA** = first acknowledgement event − `DETECTED`.
* **MTTR** = `RESOLVED` − `DETECTED`.

### 5.5 Remediation approval and execution

```mermaid
sequenceDiagram
  autonumber
  participant RP as Remediation Agent
  participant OR as Orchestrator
  participant WA as Warden
  participant OPA as OPA
  participant K as Kubernetes API
  participant UI as Operator (Web)
  participant AU as Audit log

  RP->>OR: RemediationPlan (typed ActionProposals)
  OR->>OR: Schema validation (Pydantic, allowlisted action types)
  OR->>WA: POST /preflight {action, incident_id}
  WA->>OPA: evaluate(action, target, actor, context)
  OPA-->>WA: {allow, risk_tier, reasons, required_role}
  WA->>K: server-side dry-run of exact patch
  K-->>WA: admitted / rejected
  WA->>WA: capacity + quota checks, revision diff
  WA-->>OR: PreflightReport + precondition hash
  OR->>AU: proposal recorded
  alt risk tier LOW (read-only)
    OR->>WA: POST /execute (idempotency key)
  else MEDIUM or HIGH
    OR-->>UI: SSE approval_required (RCI, evidence, preflight)
    UI->>OR: POST /approvals {decision, reason} (role checked, HIGH needs approver role and typed confirmation)
    OR->>AU: decision recorded
    OR->>WA: POST /execute (idempotency key, approval token)
  else CRITICAL
    OR->>AU: blocked
  end
  WA->>K: re-read target, compare precondition hash
  alt state changed since approval
    WA-->>OR: rejected (stale approval)
  else unchanged
    WA->>K: apply action (scoped ServiceAccount, timeout)
    K-->>WA: result
    WA->>AU: execution recorded (hash-chained)
    WA-->>OR: ExecutionResult
    OR->>OR: recovery verification window
  end
```

**Risk tiers (policy-as-code in OPA/Rego, unit-tested with `opa test`)**

| Tier | Examples | Gate |
|---|---|---|
| LOW | Collect diagnostics, run health check, read logs/describe | Auto-execute; recorded |
| MEDIUM | Restart one pod owned by a ReplicaSet; `rollout restart`; scale within HPA bounds / ±50 % | One `responder` approval |
| HIGH | Roll back a deployment; scale beyond bounds; cordon a node | `approver` role + typed confirmation + passing pre-flight; approval expires after 15 minutes |
| CRITICAL | Delete namespaces/PVCs/Deployments, `exec` into pods, drain nodes, anything outside allowlisted namespaces | Blocked by default |

**Safety properties of Warden**
* Separate process and ServiceAccount; namespace-scoped `Role` (only `meridian`), only the verbs its catalogue needs.
* Action catalogue is code: each action is a Pydantic schema + a handler; there is no generic "run command".
* Precondition hash (target's `resourceVersion` + relevant spec digest) prevents time-of-check/time-of-use races.
* Idempotency keys, per-incident action limits, global rate limit, execution timeouts.
* Rollback defined per action where feasible (e.g. scale → previous replica count; rollback → roll forward to the recorded revision).
* Audit records are hash-chained (each row stores the SHA-256 of the previous row) so tampering is detectable.

### 5.6 Infrastructure topology (demo environment: *Meridian*)

*Meridian* is a small, purpose-built e-commerce system written for AEGIS (we do not reuse the much larger OpenTelemetry Demo, which needs more memory than a laptop can spare alongside AEGIS). It is **simulated workload on real infrastructure**: the services, metrics, logs and traces are real; the traffic comes from a load generator; faults are injected deliberately and labelled as such.

```mermaid
flowchart LR
  LG["k6 load generator<br/>(simulated users)"] --> GW["gateway"]
  GW --> CAT["catalog"]
  GW --> ORD["orders"]
  ORD --> PAY["payments"]
  ORD --> INV["inventory"]
  PAY --> PSP["psp-sim<br/>(simulated external PSP)"]
  CAT --> RC[("Redis cache")]
  ORD --> PGO[("PostgreSQL: orders")]
  INV --> PGO

  subgraph NodeA["kind worker 1"]
    GW
    CAT
    RC
  end
  subgraph NodeB["kind worker 2"]
    ORD
    PAY
    INV
    PGO
  end
  PSP
```

### 5.7 Deployment architecture

```mermaid
flowchart TB
  subgraph Dev["Developer laptop (Windows 11 + WSL2 + Docker Desktop)"]
    subgraph Compose["Docker Compose (profiles: core, obs, demo, ml)"]
      C1["aegis-api, aegis-worker, aegis-web"]
      C2["warden, opa, sentinel"]
      C3["postgres, redis, qdrant, mlflow"]
      C4["prometheus, alertmanager, grafana,<br/>loki, alloy, otel-collector, jaeger"]
      C5["meridian services + k6"]
    end
    subgraph Kind["kind cluster (cluster testing)"]
      NS1["ns: aegis-system<br/>api, worker, web, warden, opa, sentinel"]
      NS2["ns: aegis-data<br/>postgres, redis, qdrant"]
      NS3["ns: observability<br/>kube-prometheus-stack, loki, alloy,<br/>otel-collector, jaeger"]
      NS4["ns: meridian<br/>demo services"]
      NS5["ns: chaos-mesh<br/>(optional)"]
    end
  end

  subgraph GH["GitHub"]
    GA["Actions: lint, type-check, test,<br/>opa test, build, scan, eval smoke"]
    GHCR["GHCR container images"]
  end

  subgraph Cloud["Optional cloud (Terraform)"]
    MK["Small managed K8s cluster<br/>(documented, cost-warned, not required)"]
  end

  GA --> GHCR
  GHCR -->|Helm umbrella chart| Kind
  GHCR -->|Helm| MK
```

* **Local development:** Docker Compose with profiles so you only run what you need (the full stack is memory-heavy).
* **Cluster testing:** kind with 1 control-plane + 2 workers; observability via the `kube-prometheus-stack`, Loki and Jaeger Helm charts; AEGIS via its own umbrella Helm chart.
* **Kubernetes policies:** built-in `ValidatingAdmissionPolicy` (CEL) to forbid privileged pods and enforce resource limits in `meridian` and `aegis-system` — no extra admission controller needed. `NetworkPolicy` restricts Warden's egress to the Kubernetes API and OPA.
* **Terraform:** used only where it adds value — an optional module for a small managed cluster for a public demo. Local clusters are created by scripts, because wrapping `kind` in Terraform adds ceremony without benefit.

### 5.8 Data model (core tables, PostgreSQL)

`incidents`, `alerts`, `incident_events` (append-only timeline), `evidence_items`, `hypotheses`, `falsification_tests`, `action_proposals`, `approvals`, `executions`, `audit_log` (hash-chained), `agent_runs`, `tool_calls`, `llm_calls` (model, tokens, cost, latency), `changes`, `topology_snapshots`, `memory_items`, `users`, `roles`, `api_keys`, plus LangGraph checkpoint tables. Migrations with Alembic.

### 5.9 Security architecture

| Threat | Control |
|---|---|
| Prompt injection via logs, alert annotations, runbooks | Untrusted content is wrapped in delimited data blocks and never placed in system instructions; agents have no write tools; all outputs are schema-validated; actions are policy-checked deterministically; a detector flags injection-like patterns as *security evidence* rather than obeying them |
| Secrets in telemetry reaching an LLM | Redaction pipeline before any LLM call (pattern + entropy detectors for keys, tokens, connection strings, emails); Secret values are never read — only names and metadata |
| Excessive agency | LLM proposes typed actions only; Warden is the sole writer; least-privilege Role; CRITICAL blocked by default |
| Approval replay or stale approvals | Approval tokens bound to action digest, expiry, precondition hash |
| Unauthorised API use | JWT auth (OIDC-ready), RBAC roles `viewer`/`responder`/`approver`/`admin`, rate limiting in Redis, HMAC-verified Alertmanager webhook |
| Tampering with history | Hash-chained audit log; verification endpoint and CLI |
| Supply chain | Pinned dependencies (lockfiles), image scanning (Trivy) and dependency review in CI, non-root containers, read-only root filesystem where possible |

---

## 6. Final technology stack

| Layer | Choice | Why (and what was rejected) |
|---|---|---|
| Frontend framework | **React 19 + TypeScript + Vite** | SPA behind auth; no SEO or SSR need, so Next.js would add server complexity without benefit |
| Styling | **Tailwind CSS v4** with design tokens as CSS variables | Fast iteration with an enforced token system |
| Primitives | **Radix UI** (via shadcn/ui-style local components) | Accessibility for free; components are owned and restyled, not a template look |
| Motion | **Motion** (Framer Motion) | State-transition animation; respects `prefers-reduced-motion` |
| Charts | **Apache ECharts** | Large time-series, synced crosshairs, data zoom, mark areas for anomaly bands — Recharts struggles with dense series |
| Graphs | **React Flow (xyflow) + elkjs** | Agent workflow DAG and topology with automatic layered layout |
| Data fetching / state | **TanStack Query**, **Zustand**, **React Router** | Server cache vs UI state separated |
| Frontend tests | **Vitest**, **Testing Library**, **Playwright** (E2E + visual) | |
| Backend | **Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 (async), Alembic** | Type-safe, async, OpenAPI out of the box |
| Realtime | **Server-Sent Events** via Redis pub/sub fan-out | See ADR-0003 |
| Event bus / queue | **Redis Streams** (consumer groups) | Already needed for cache and rate limiting; avoids Kafka/RabbitMQ overhead |
| Orchestration | **LangGraph** + `PostgresSaver` checkpointer | Graph, interrupts, time-travel; LangChain used only for model adapters |
| LLM providers | Provider-agnostic router: **Gemini** (default, free tier for development), **Claude**, **OpenAI**, **Ollama** (local/offline) | Fallback chain; deterministic *replay* provider for tests (recorded responses) |
| Embeddings | **BAAI/bge-small-en-v1.5** (Sentence Transformers / FastEmbed) | Small, strong, runs on CPU |
| Sparse / BM25 | **Qdrant sparse vectors with BM25** | Hybrid search inside one store; no Elasticsearch |
| Reranker | **bge-reranker-base** cross-encoder | Measurable precision gain; evaluated in Phase 7 |
| Vector DB | **Qdrant** | Native hybrid (dense + sparse) fusion, payload filters, light footprint |
| Anomaly detection | **NumPy, pandas, scikit-learn** (Isolation Forest), **statsmodels** (STL seasonal baseline), **ruptures** (change-point), optional **PyTorch** LSTM autoencoder as a comparison | Statistical baselines first, ML second; compare honestly |
| Log mining | **Drain3** | Deterministic log template extraction |
| Graph | **NetworkX** in-process, persisted to PostgreSQL | See ADR-0004 |
| Policy | **Open Policy Agent (Rego)** | Industry-standard policy-as-code, unit-testable, separate from app code |
| Kubernetes client | **kubernetes** Python client | |
| Observability | **Prometheus, Alertmanager, Grafana, Loki, Grafana Alloy, OpenTelemetry Collector, Jaeger** | Alloy replaces Promtail, which reached end of life in March 2026 (ADR-0005) |
| LLM observability | **OpenTelemetry GenAI semantic conventions → Jaeger**, token/cost tables in PostgreSQL | No extra LLM-ops vendor |
| MLOps | **MLflow** (tracking + model registry) | DVC not adopted: datasets are generated by versioned scripts and small; revisit if large external datasets are added |
| Chaos | Scripted faults + **Chaos Mesh** (optional, for network faults in kind) | |
| Load | **k6** | Lightweight, scriptable |
| Containers / K8s | **Docker, Docker Compose, kind, Helm** | |
| IaC | **Terraform** (optional cloud module only) | |
| CI/CD | **GitHub Actions**, GHCR | Includes a `windows-latest` job for unit tests, since the developer uses Windows |
| Python tooling | **uv**, **ruff**, **mypy**, **pytest** | Fast, Windows-friendly |
| JS tooling | **pnpm**, **ESLint**, **TypeScript strict** | |
| Security | **argon2** password hashing, JWT, Redis rate limiter, Trivy, Dependabot | |

---

## 7. Frontend design direction and brand

### 7.1 Brand

* **Name:** AEGIS (the mythological shield — protection, not aggression).
* **Tagline:** *From infrastructure anomalies to intelligent, evidence-backed resolution.*
* **Short line for the UI and social:** *Proof, not prose.*
* **Personality:** calm under pressure, exacting, candid about uncertainty. Never theatrical.
* **Logo concept:** a monoline open chevron forming an "A" with no crossbar; the crossbar is replaced by a short **seismograph trace** in acid-lime that rises once and settles flat — the incident, then the resolution. The wordmark is `AEGIS` in IBM Plex Mono Medium with wide letter-spacing (+12 %). No shields, no brains, no sparkles.
* **Voice:** precise, active, unhedged where evidence is strong and explicit about doubt where it is not ("Confidence 0.62 — two tests inconclusive").

### 7.2 Design principles

1. **Evidence before opinion.** Every AI statement sits next to the evidence it cites.
2. **Colour is a signal, not decoration.** Neutral surfaces dominate; colour appears only where state demands attention.
3. **Dense but legible.** Engineers want information density; we get it through typographic hierarchy and alignment, not cramming.
4. **Motion explains change.** Animate state transitions (a hypothesis being refuted, an agent finishing) and nothing else.
5. **Never by colour alone.** Every state has a shape and a label as well as a colour.
6. **Honest states.** Loading, empty, partial, stale and error states are designed, not afterthoughts; simulated data is always labelled.

### 7.3 Colour system — *Obsidian & Ivory, with signal colours*

Contrast ratios below were computed with the WCAG 2.x relative-luminance formula against the canvas (`#0E0F0C`) and the most-used surface (`#161712`).

| Token | Hex | Role | Contrast vs canvas / surface‑1 |
|---|---|---|---|
| `--canvas` | `#0E0F0C` | App background (warm near-black, slight olive) | — |
| `--surface-1` | `#161712` | Panels | — |
| `--surface-2` | `#1E201A` | Raised panels, table headers | — |
| `--surface-3` | `#272A22` | Popovers, hover | — |
| `--line` | `#3A3D33` | Hairline dividers (decorative) | 1.7 / 1.6 |
| `--line-strong` | `#666A5B` | Input and control borders (meets 3:1 non-text) | 3.5 / 3.2 |
| `--ink` | `#EDE8DA` | Primary text (warm ivory) | 15.7 / 14.7 |
| `--ink-2` | `#B8B3A2` | Secondary text | 9.2 / 8.6 |
| `--ink-3` | `#8C8878` | Muted text, metadata (not on `surface-3`, where it drops to 4.1:1) | 5.4 / 5.1 |
| `--signal` | `#C8F25A` | **AEGIS is acting**: agent activity, in-progress, focus ring | 14.9 / 14.0 |
| `--copper` | `#D08A5C` | **Change**: deployments, config changes, change markers | 6.8 / 6.4 |
| `--healthy` | `#6CC08C` | Healthy (deep-forest green, lifted for legibility) | 8.7 / 8.2 |
| `--warning` | `#E6AE45` | Warning (amber) | 9.6 / 9.0 |
| `--critical` | `#F2683F` | Critical (burnt orange) | 6.3 / 5.9 |
| `--info` | `#93B8B2` | Informational (desaturated sea-glass; deliberately not blue) | 8.9 / 8.4 |
| `--resolved` | `#A7B29A` | Resolved (quiet sage — finished things recede) | 8.7 / 8.1 |

Semantic glyphs (shape + colour + label): healthy `●`, warning `▲`, critical `◆`, info `■`, in-progress animated `◐`, resolved `✓`.

**Primary buttons** are ivory fill with obsidian text (15.7:1) — the lime is reserved for machine activity so it keeps its meaning. Obsidian on lime is 14.9:1 where lime fills are used (e.g. the "agent running" pill).

**Paper mode** (postmortem and report views only, and print): background `#F4F0E6`, ink `#1A1B16` (15.2:1), secondary `#4A4A40` (7.9:1), critical `#B23A16` (5.3:1), healthy `#2F6B45` (5.6:1), warning `#8A5A00` (5.2:1). A full light theme is not planned: control-room use is dark, while long-form reading and printing benefit from paper — so paper exists exactly where it helps.

### 7.4 Typography

| Role | Typeface | Why |
|---|---|---|
| UI text | **IBM Plex Sans** (400/500/600) | Designed to express an engineered, industrial character; excellent small-size legibility; open licence |
| Data, IDs, queries, timestamps, metrics | **IBM Plex Mono** (400/500) with tabular figures | Shares Plex's skeleton, so mixed lines look like one system; numbers align in tables and counters |
| Editorial display (page titles, incident titles, report headings) | **Instrument Serif** (used sparingly, ≥ 28 px) | Gives the editorial, "briefing document" tone that separates AEGIS from generic dashboards |

Type scale (px / line-height): 11/16 (micro, mono labels, uppercase +6 % tracking) · 12/16 · 13/20 (default UI) · 14/20 · 16/24 · 20/28 · 28/32 (serif) · 40/44 (serif) · 56/60 (serif, landing only).

### 7.5 Spacing, shape and elevation

* 4 px base grid: 4, 8, 12, 16, 20, 24, 32, 40, 48, 64.
* Radii: 2 px (chips, inputs), 4 px (panels), never pills except status dots. Industrial, not bubbly.
* Elevation by surface tone and hairlines, not drop shadows; one shadow (`0 8px 24px rgb(0 0 0 / .45)`) for popovers only.
* No gradients except a single, very subtle vignette on the Command Center canvas.

### 7.6 Navigation and layout

* **Left rail** (56 px collapsed / 232 px expanded): grouped as *Operate* (Command Center, Live Incidents, Approvals), *Investigate* (Workspace, RCA Explorer, Logs, Metrics, Topology, Agents), *Learn* (History, Knowledge, Analytics), *Govern* (Settings & Policies).
* **Top bar:** environment badge (`LOCAL · SIMULATED WORKLOAD` in copper when Meridian scenarios are active), global search / command palette (`Ctrl+K`), live connection indicator, user and role.
* **Incident ribbon:** a thin persistent strip under the top bar listing active SEV1/SEV2 incidents, visible on every page.
* **Grid:** 12 columns, 16 px gutters, max content width 1600 px; panels snap to the grid.

### 7.7 Signature screen — Incident Investigation Workspace

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ INC-0142  ◆ SEV2  "orders: 5xx rate 18%"   [DETECTED▸TRIAGED▸INVESTIGATING▸…] │
│ owner: —   MTTD 00:41  elapsed 06:12   budget 31k/60k tokens   [Acknowledge]   │
├───────────────┬──────────────────────────────────────────────┬───────────────┤
│ THE SQUAD     │ SEISMOGRAPH (synced time-series)              │ EVIDENCE      │
│ ◐ Infra  3 tl │ error rate ─────╱╲╱────── ◆ alert             │ LEDGER        │
│ ✓ Logs   2 tl │ p95 latency ────╱───────                      │ EV-031 PromQL │
│ ◐ Deploy 1 tl │ restarts   ▁▁▁▁▇▇▁                             │  sha256 9f2c… │
│ · RCA         │ ◇ copper change marker: orders v1.8.2         │  [replay]     │
│ · Verify      │ log burst density ░░▓▓▓░                       │ EV-032 LogQL  │
│ · Remediate   │──────────────────────────────────────────────│ …             │
│ · Report      │ HYPOTHESIS TRIBUNAL                            ├───────────────┤
│               │ H1 bad deploy v1.8.2   0.81 ████████░  3✓ 0✗   │ REMEDIATION   │
│ tool call log │ H2 DB pool exhaustion  0.22 ██░░░░░░░  1✓ 2✗   │ DOCKET        │
│ (streaming)   │ H3 PSP latency         0.04 ░░░░░░░░░  refuted │ rollback →1.8.1│
│               │                                                │ RCI 0.72 ▸why │
│               │                                                │ [Approve][Reject]│
└───────────────┴──────────────────────────────────────────────┴───────────────┘
```

* Left: **The Squad** — one lane per agent, live status glyph, current tool call streaming in mono, tokens and duration.
* Centre: **Seismograph** — vertically stacked, crosshair-synced ECharts panels with anomaly bands (lime hatch), copper change markers and the alert moment; below it the **Tribunal** docket with confidence bars and test outcomes, animating as tests resolve.
* Right: **Evidence Ledger** and **Remediation Docket** with the RCI decomposition, pre-flight results and approval controls.
* Responsive: ≥ 1440 px three columns; 1024–1439 px the Ledger becomes a slide-over; < 1024 px tabs (Squad / Timeline / Tribunal / Ledger / Docket). The workspace is designed for desktop; mobile gets a read-only incident view and approvals.

### 7.8 Other pages (summary; full specs in Phase 2)

| Page | Core content |
|---|---|
| Command Center | Health strip per service (SLO, glyph), active incidents, critical alerts, incident trend, MTTR/MTTA cards *with sample sizes*, agent activity sparkline, recent changes feed, top affected services |
| Live Incident Operations | Real-time feed, filters, grouping, bulk acknowledge, dedup clusters |
| RCA Explorer | Cross-incident hypothesis browser, calibration plots, refuted-hypothesis analysis |
| Agent Activity Monitor | Decision Graph (React Flow), per-agent status, tool calls, durations, tokens, retries, errors |
| Infrastructure Topology | Interactive graph (services/pods/nodes), health overlay, blast-radius mode, incident propagation animation |
| Metrics & Observability | RED/USE boards per service, PromQL templates, links to Grafana |
| Log Intelligence Explorer | Template clusters (Drain3), anomaly scores, LogQL, trace jump |
| Remediation Approval Center | Pending approvals queue, RCI, pre-flight, history, audit verification |
| Historical Incident Intelligence | Search, similarity, recurrence analysis, postmortems |
| Knowledge Base / Runbooks | Documents, retrieval playground with scores and citations |
| Analytics & Reliability Reports | MTTD/MTTA/MTTR trends, Proving Ground scoreboard, cost per incident |
| Settings & Security Policies | Users/roles, policy viewer (Rego), budgets, model routing, API keys |

### 7.9 Interaction patterns

Command palette (`Ctrl+K`) for navigation and actions; keyboard shortcuts for approve/reject guarded by confirmation; optimistic UI only for non-destructive actions; toasts for background events with a persistent notification tray; skeletons that match final layout; designed empty states that say what will appear and why; error states with retry and a correlation ID; `prefers-reduced-motion` honoured everywhere.

### 7.10 Landing page concept

A single editorial page: an obsidian hero with the seismograph logo animating once (incident spike, then settle), the line *Proof, not prose.*, a 40-second muted loop of the Tribunal refuting a hypothesis, three columns (Show the proof / Try to be wrong / Act within guard-rails), an architecture diagram, and the Proving Ground scoreboard — showing only measured numbers with their sample sizes.

---

## 8. Implementation roadmap

Each phase ends with: working code, tests passing, PowerShell instructions verified for syntax, a progress-tracker update and small, logically separated commits pushed to GitHub.

| Phase | Scope | Key deliverables | Exit criteria |
|---|---|---|---|
| **0–1** | Discovery and architecture | This blueprint, ADRs, progress tracker, repo hygiene | Reviewed and accepted |
| **2** | Design system and frontend foundation | Full design spec; tokens; Vite/React/TS app shell; nav, layout, core components (badge, glyph, panel, table, chart wrapper, toast, skeleton, empty/error states); Storybook-style component gallery page; fixtures **labelled FIXTURE** behind a typed API client generated from the OpenAPI contract | `pnpm build`, lint, type-check and component tests pass; accessibility checks pass |
| **3** | Backend and database | FastAPI skeleton, config, structured logging, auth/RBAC, Alembic migrations, incident model + state machine, audit hash chain, health checks, OpenAPI | Unit + integration tests (testcontainers PostgreSQL) pass |
| **4** | Observability and demo app | Meridian services with OTel; Compose profiles; Prometheus rules (RED/USE/SLO); Alertmanager; Loki + Alloy; Jaeger; Grafana dashboards | Live metrics/logs/traces visible; an injected fault fires an alert |
| **5** | Ingestion and triage | Alertmanager webhook (HMAC), normaliser, fingerprint dedup, grouping, Triage Agent, LLM router + replay provider | Alert → incident in UI via API; dedup tests |
| **6** | Agent orchestration | LangGraph graph, Infra/Logs/Deploy agents, Send fan-out, checkpoints, retries, timeouts, interrupts, Budget Governor, GenAI tracing | End-to-end run on a scenario with recorded LLM responses |
| **7** | RAG | Corpus (runbooks, postmortems, K8s docs excerpts with licence notes), chunking, embeddings, Qdrant hybrid, reranker, citations, Recall@K/MRR evaluation | Retrieval eval report committed |
| **8** | Anomaly detection | Sentinel: robust z-score/EWMA, STL seasonal baseline, change-point, Isolation Forest; MLflow; evaluation on scenario data and the public Numenta Anomaly Benchmark (NAB) | Comparison table with precision/recall/latency |
| **9** | Root cause analysis | Correlation Engine, topology graph, Change Intelligence, RCA Agent, Verification Agent, Falsification Runner, Evidence Ledger | Tribunal works end to end; ablation harness ready |
| **10** | Remediation and safety | Warden, action catalogue, OPA policies + tests, pre-flight, approvals, execution, recovery verification, rollback, RCI | Policy tests pass; approved action fixes a scenario in kind |
| **11** | Real-time frontend integration | SSE, all 13 pages on real data, Tribunal animations, topology, decision graph | Playwright E2E: alert → approval → resolved |
| **12** | Testing and benchmarking | Proving Ground runner, ≥ 10 scenarios, baselines vs single vs multi-agent vs +Tribunal, calibration, cost, API latency | Reproducible benchmark report with confidence intervals |
| **13** | Docker and Kubernetes | Hardened images, Helm umbrella chart, kind scripts, ValidatingAdmissionPolicies, NetworkPolicies, optional Terraform | `helm install` on kind passes smoke tests |
| **14** | CI/CD and MLOps | GitHub Actions (lint/type/test incl. Windows job, opa test, build, Trivy, eval smoke), GHCR publish, MLflow registry promotion | Green pipeline on `main` |
| **15** | Optimisation and documentation | Performance tuning from measurements, README, architecture docs, demo video storyboard, résumé/LinkedIn/portfolio material, interview Q&A, final zip | Fresh-clone reproduction following README succeeds |

A deliberate refinement: Phase 2 builds the frontend against the **OpenAPI contract** with clearly labelled fixtures, then Phase 11 swaps fixtures for live data. This keeps the frontend moving without ever presenting fake data as live.

### 8.1 Proposed repository layout

```
.
├── frontend/                  # React + TS + Vite app (aegis-web)
├── backend/                   # Python package `aegis` (api + worker)
│   ├── src/aegis/
│   │   ├── api/               # FastAPI routers, SSE, deps
│   │   ├── core/              # config, logging, errors, ids
│   │   ├── incidents/         # models, state machine, dedup, grouping
│   │   ├── agents/            # 8 agents: prompts, schemas, nodes
│   │   ├── orchestration/     # LangGraph graphs, state, checkpointer
│   │   ├── tools/             # PromQL/LogQL/trace/K8s read tools (templated)
│   │   ├── correlation/       # deterministic correlation engine, falsification runner
│   │   ├── knowledge/         # RAG ingestion + retrieval
│   │   ├── topology/          # graph builder, blast radius
│   │   ├── llm/               # provider router, budgets, replay provider
│   │   ├── security/          # auth, RBAC, redaction, injection detection
│   │   ├── audit/             # hash-chained audit log
│   │   └── db/                # SQLAlchemy models, session
│   ├── migrations/            # Alembic
│   └── tests/                 # unit, integration
├── services/
│   ├── warden/                # remediation executor (least privilege)
│   └── sentinel/              # anomaly detection service
├── demo/meridian/             # sample microservices + k6 load
├── observability/             # prometheus, alertmanager, grafana, loki, alloy, otel-collector, jaeger
├── policies/                  # OPA Rego policies + tests
├── knowledge/                 # RAG corpus: runbooks, postmortems, docs (with sources)
├── scenarios/                 # chaos scenarios with ground truth
├── evaluation/                # Proving Ground runner, datasets, reports
├── ml/                        # experiments, notebooks, training scripts
├── deploy/
│   ├── compose/               # docker-compose files and profiles
│   ├── kubernetes/            # kind config, raw manifests, admission policies
│   ├── helm/aegis/            # umbrella chart
│   └── terraform/             # optional cloud module
├── scripts/                   # *.ps1 (Windows) and *.sh equivalents
├── docs/
│   ├── blueprint/  adr/  architecture/  design/  postmortems/
├── .github/workflows/
├── PROGRESS.md
├── README.md  CONTRIBUTING.md  LICENSE  .env.example
```

Changes from the suggested layout: `services/` separates the two independently deployed back-end services with different privileges (Warden must not share a process with the agents); `policies/` is top-level so policy changes are reviewed on their own; runbooks live under `knowledge/` because they are RAG corpus *and* human documentation; deployment assets are grouped under `deploy/`.

---

## 9. Technical risks and mitigations

| # | Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| R1 | LLM hallucinated root causes | High | High | Evidence citation enforcement, Tribunal falsification, schema validation, confidence thresholds with escalation |
| R2 | Nondeterministic LLMs make tests flaky and demos fragile | High | High | Replay provider (recorded responses keyed by prompt hash) for tests and offline demos; temperature 0; evaluation over repeated runs with confidence intervals |
| R3 | Laptop cannot run the full stack | High | High | Compose profiles; memory limits per container; Meridian kept small; documented minimum (16 GB) and `.wslconfig` guidance; kind used only for cluster phases |
| R4 | LLM cost or free-tier rate limits | Medium | Medium | Budget Governor, small-model routing, caching, Ollama fallback, replay mode |
| R5 | Prompt injection via logs | Medium | High | Section 5.9 controls; red-team scenario in the Proving Ground that plants an injection string in logs |
| R6 | Unsafe remediation | Low (by design) | Critical | Warden isolation, OPA, dry-run, TOCTOU checks, CRITICAL blocked, least privilege, audit |
| R7 | Evaluation bias (we write both the faults and the detector) | High | Medium | Held-out scenarios written before tuning, public NAB data for anomaly detection, report ablations not just best numbers, publish failure cases |
| R8 | Scope creep | High | High | MVP / v1 / later tiers above; each phase has exit criteria; "later" items are not started until MVP is green |
| R9 | Windows-specific friction (line endings, paths, Docker networking) | Medium | Medium | `.gitattributes` (LF for code, CRLF for `.ps1`), PowerShell scripts, `windows-latest` CI job, avoiding bash-only tooling in the main path |
| R10 | Library churn (LangGraph, Tailwind, Alloy APIs) | Medium | Medium | Lockfiles, pinned versions, thin adapter layers |
| R11 | Correlation presented as causation | Medium | High | Vocabulary enforced in schemas (`correlated_with` vs `supported_cause`), Tribunal tests, UI labels "correlated" separately from "survived falsification" |
| R12 | Secrets leaking into prompts or the repo | Low | High | Redaction pipeline, `.env.example` only, secret scanning in CI, never reading Secret values |

---

## 10. Timeline and resource requirements

### 10.1 Effort estimate

Estimates assume one developer working with AI assistance at **~15–20 hours per week**. They are planning estimates, not commitments; actuals will be recorded in `PROGRESS.md`.

| Phase | Weeks (part-time) |
|---|---|
| 2 Design system + frontend foundation | 1.5 |
| 3 Backend + database | 1.5 |
| 4 Observability + Meridian | 2 |
| 5 Ingestion + triage | 1 |
| 6 Agent orchestration | 2 |
| 7 RAG | 1.5 |
| 8 Anomaly detection | 1.5 |
| 9 Root cause analysis + Tribunal | 2 |
| 10 Remediation + safety | 2 |
| 11 Real-time frontend integration | 2 |
| 12 Testing + benchmarking | 1.5 |
| 13 Docker + Kubernetes | 1.5 |
| 14 CI/CD + MLOps | 1 |
| 15 Optimisation + documentation | 1 |
| **Total** | **≈ 22 weeks part-time (≈ 11–12 weeks full-time)** |

A demonstrable MVP slice (alert → investigation → Tribunal → approval → recovery for 3 scenarios) is targeted at the end of Phase 10, before the full UI integration.

```mermaid
gantt
  title AEGIS roadmap (part-time, weeks from start)
  dateFormat  X
  axisFormat  %s
  section Foundation
  Design system + FE shell        :p2, 0, 2
  Backend + DB                    :p3, 2, 3
  Observability + Meridian        :p4, 3, 5
  section Intelligence
  Ingestion + triage              :p5, 5, 6
  Agent orchestration             :p6, 6, 8
  RAG                             :p7, 8, 10
  Anomaly detection               :p8, 10, 11
  RCA + Tribunal                  :p9, 11, 13
  Remediation + safety            :p10, 13, 15
  section Product
  Real-time FE integration        :p11, 15, 17
  Testing + benchmarking          :p12, 17, 18
  Docker + Kubernetes             :p13, 18, 20
  CI/CD + MLOps                   :p14, 20, 21
  Optimisation + docs             :p15, 21, 22
```

### 10.2 Hardware and software

| Resource | Minimum | Recommended |
|---|---|---|
| RAM | 16 GB (run Compose profiles selectively) | 32 GB (full stack + kind) |
| CPU | 4 cores | 8 cores |
| Disk free | 40 GB | 80 GB |
| OS | Windows 10/11 with WSL2 | Windows 11 + WSL2 |
| Tools | Git, Docker Desktop, Python 3.12, `uv`, Node.js 22 LTS, `pnpm`, `kubectl`, `kind`, `helm` | + OPA CLI, k6 |
| GPU | Not required (all models are CPU-sized) | Optional for local LLM via Ollama |

### 10.3 External services and cost

* **LLM API:** Gemini API free tier is enough for development; any provider can be swapped in. Token usage per incident will be *measured* in Phase 12 and reported — no estimate is claimed before then. Replay mode keeps CI and demos free.
* **GitHub:** free (public repository, Actions minutes for public repos, GHCR).
* **Cloud:** none required. The optional Terraform cloud demo has real costs and will be documented with a tear-down script.

---

*Next step: Phase 2 — UI/UX design specification and frontend foundation.*
