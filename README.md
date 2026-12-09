<div align="center">

# AEGIS

### Autonomous AI Incident Intelligence & Response Platform

*From infrastructure anomalies to intelligent, evidence-backed resolution.*

**Proof, not prose.**

`status: Phase 1 complete — architecture accepted for review, implementation starting at Phase 2`

</div>

---

AEGIS is an AI-powered SRE platform for Kubernetes. It detects incidents, investigates them with a team of specialised AI agents, proposes safe remediations and executes approved actions with a complete audit trail.

What makes it different is that **every conclusion is proof-carrying**:

| | |
|---|---|
| **Show the proof** | Every claim cites re-executable evidence — the exact PromQL/LogQL query, time window and a digest of the result. |
| **Try to be wrong** | The *Hypothesis Tribunal*: a Verification Agent designs falsification tests for each root-cause hypothesis, and a deterministic runner executes them before anything is recommended. |
| **Act within guard-rails** | LLMs only *propose* typed actions. An isolated executor (Warden) validates them with policy-as-code (OPA), dry-runs them, waits for human approval where required, executes, verifies recovery and records everything in a tamper-evident audit log. |
| **Measure, don't assert** | The *Proving Ground* injects labelled failures into a demo system and scores detection, root-cause accuracy and remediation — no performance number is published until it has been measured. |

## Documentation

* **[Product & architecture blueprint](docs/blueprint/AEGIS-blueprint.md)** — vision, competitive analysis, 17 feature proposals, architecture diagrams, stack, design system, roadmap, risks.
* **[Architecture Decision Records](docs/adr/README.md)**
* **[Progress tracker](PROGRESS.md)**

## Planned stack (summary)

React · TypeScript · Vite · Tailwind · ECharts · React Flow — FastAPI · Pydantic · PostgreSQL · Redis — LangGraph · Qdrant · Sentence Transformers · scikit-learn · MLflow — OPA — Prometheus · Alertmanager · Loki · Grafana Alloy · OpenTelemetry · Jaeger · Grafana — Docker · Kubernetes (kind) · Helm · GitHub Actions · Terraform (optional).

## Quick start

Not yet runnable — setup instructions for Windows PowerShell will be added as each phase lands.

## Licence

[MIT](LICENSE)
