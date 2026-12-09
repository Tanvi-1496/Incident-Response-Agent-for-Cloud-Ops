# AEGIS — Progress Tracker

_Last updated: 2026-12-09_

## Phase status

| Phase | Title | Status |
|---|---|---|
| 0 | Product discovery and research | ✅ Complete |
| 1 | Final architecture and technology selection | ✅ Complete |
| 2 | UI/UX design system and frontend foundation | ✅ Complete (pages are wired to the APIs in Phase 11) |
| 3 | Backend architecture and database | ✅ Complete |
| 4 | Observability infrastructure + Meridian demo app | ✅ Complete |
| 5 | Incident ingestion and classification | ✅ Complete |
| 6 | AI agent orchestration | ✅ Complete |
| 7 | RAG and operational knowledge | ✅ Complete |
| 8 | ML-based anomaly detection (Sentinel) | ⏭️ Next |
| 9 | Root cause analysis + Hypothesis Tribunal | 🟡 Partly done: RCA and the Tribunal are complete; topology and cross-service grouping remain |
| 10 | Remediation engine and safety (Warden) | ⬜ Not started |
| 11 | Real-time frontend integration | ⬜ Not started |
| 12 | Testing and benchmarking (Proving Ground) | 🟡 Partly done: a seeded scenario generator exists; scenarios, CLI and benchmarks remain |
| 13 | Docker and Kubernetes deployment | 🟡 Partly done: images and the Compose stack are done; Helm and kind remain |
| 14 | CI/CD and MLOps | ⬜ Not started |
| 15 | Final optimisation and documentation | ⬜ Not started |

## What works today (verified)

- **Alert to incident:** Alertmanager → signed webhook → incident, with dedup and the table-driven lifecycle. This was verified live against the Compose stack (`docs/observability.md`).
- **Investigation graph:** LangGraph runs load_context → triage → three parallel specialists → correlation → RCA → Hypothesis Tribunal → knowledge → conclude. It uses Postgres checkpoints, per-node timeouts and retries, and a Redis-locked job worker.
- **Live investigation:** verified on real Prometheus, Loki and Jaeger data.
  - Inventory DB-pool leak (INC-0003): concluded `root_cause_identified`, pool exhaustion at 79%, with CPU saturation refuted.
  - The incident had been mitigated inside the window. The worst-segment rule added in this phase is what lets AEGIS still conclude.
- **LLM router:** Gemini (default), Claude, OpenAI and Ollama adapters. Schema validation, one repair retry, a fallback chain ending in a deterministic heuristic reasoner, per-incident token budgets and usage accounting.
  - With no API key, everything runs on the heuristic path, labelled as such.
- **Evidence Ledger:** every query is allowlisted, stored with its window and a SHA-256 digest, and replayable. Derived (test) and knowledge evidence cite or pin their sources.
- **Knowledge (Phase 7):** a 14-document corpus. Hybrid dense + BM25 retrieval with RRF, Qdrant or in-process store, citations to a section, an ingest CLI, and retrieval evaluation.
  - Validated memory of human-confirmed root causes, with recall of similar incidents.
  - Measured results: `docs/evaluation/retrieval.md`.

## Tests passed

| Date | Suite | Result |
|---|---|---|
| 2026-12-09 | Backend unit + integration (`uv run pytest`, Postgres + Redis) | 119 passed |
| 2026-12-09 | ruff check, ruff format --check, mypy --strict (82 source files) | Clean |
| 2026-12-09 | Retrieval eval, fastembed + Qdrant (24 queries) | hybrid: Recall@5 0.944, MRR 0.979, nDCG@5 0.908 |
| 2026-12-09 | Noise false-positive check for the worst-segment rule (3000 seeded series) | 0 false positives |

## Verification log

| Date | Check | Result |
|---|---|---|
| 2026-12-09 | Blueprint Mermaid diagrams rendered with mermaid-cli 11 | Pass (one syntax error found and fixed) |
| 2026-12-09 | Colour tokens against the WCAG 2.x contrast formula | Text tokens ≥ 4.5:1 on canvas/surface-1/2 |
| 2026-12-09 | Alertmanager → AEGIS incident on the live stack | Pass (INC-0001) |
| 2026-12-09 | Live investigation of an injected `db_pool_leak` | Pass after two fixes (see Known issues, resolved) |
| 2026-12-09 | Qdrant collection created and queried by `aegis eval retrieval` | Pass |

## Known issues

- **Cross-service alerts open separate incidents.** For example, gateway alerts open their own incident while the orders fault is the cause. Grouping is planned in Phase 9.
- **Dedup window.** An escalated incident can absorb unrelated new alerts on the same fingerprint within the 30-minute dedup window.
- **Retrieval numbers are optimistic.** The same author wrote the corpus and labelled the queries.

### Resolved in Phase 6–7

- **Mitigated faults were diluted.** A mitigated fault was diluted by its recovery in the current-window mean. The worst sustained 2-minute segment is now also tested against the baseline.
- **Symptom hypotheses overtook mechanisms.** "Latency regression" could overtake pool exhaustion on generic signals such as a `timeout` log line. Restated signals are now non-diagnostic.
- **Confirming a root cause failed.** `operator_feedback.verdict` was `varchar(16)`, too short for `confirm_root_cause`, so confirming a root cause failed. Migration `0002` widens it. An integration test found this.

## Decisions confirmed by the owner (2026-12-09)

1. **LLM provider:** Gemini by default. The design stays provider-agnostic.
2. **Licence:** MIT.
3. **Commit identity:** `Tanvi-1496` with the GitHub noreply address. History is not rewritten.
4. **Environment:** modular and laptop-friendly, using Compose profiles (`lite` / `demo` / `full`).
5. **Build mode:** autonomous. AEGIS asks only for credentials, personal authorisation or irreversible decisions.

## Technical decisions taken autonomously

See `docs/adr/`. The decisions taken in Phases 4–7:
- Grafana Alloy rather than Promtail (ADR-0005).
- Deterministic correlation (ADR-0007).
- In-process BM25 with RRF, and reranking off by default after measurement (ADR-0008 amendment).
- Knowledge never moves a hypothesis's confidence.

## Next tasks

1. **Phase 8: Sentinel anomaly detection.**
   - Methods: robust z/EWMA baselines, seasonal decomposition, change-point detection and Isolation Forest.
   - Experiment tracking in MLflow.
   - Detections become alerts.
2. **Phase 9 (remaining):** a topology graph, cross-service incident grouping, and Change Intelligence watchers. Expose evidence replay through the API.
3. **Phase 10: Warden.** An allowlisted action catalogue, OPA policies, pre-flight checks and dry-run, approvals through a LangGraph interrupt, execution with verification and rollback, and audit.
