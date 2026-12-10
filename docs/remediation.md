# Remediation engine

AEGIS separates **recommending** a fix (AI, untrusted) from **executing** it (deterministic, allowlisted,
approval-gated). This document describes the whole path from an identified root cause to a resolved incident.

```
root_cause_identified
   │  (worker job "remediate", automatic when AEGIS_AUTO_PLAN_REMEDIATION=true; or POST /incidents/{key}/remediate)
   ▼
plan ── Remediation Planning agent: proposes ≤3 catalogue actions; deterministic sanitiser drops anything invalid
   ▼
preflight ── Warden /v1/preflight for every proposal: allowlist, policy (Python + OPA), executor support,
   │          target exists, resource limits, dry run; returns a state digest. Nothing is changed.
   ▼
await_approval ⏸  LangGraph interrupt(); state check-pointed in Postgres
   │  POST /actions/{key}/approve  (role for the tier, approval window, action digest) → job "approval" → resume
   ▼
execute ── Warden /v1/execute: re-validates, re-checks policy with the approvals, refuses if the target's state
   │        digest changed since pre-flight, per-target lock, timeout, audit chain
   ▼
verify ── re-collects the signals the action is meant to fix through the evidence catalogue and judges them
   │        against the pre-incident baseline → resolved, or escalated (rollback offered)
   ▼
report ── Reporting agent: summary markdown (facts from the database, narrative grounded to ledgered evidence)
```

Any refusal, failure or rejection skips to `report`, and the incident moves to `escalated` or `failed` with the
reason on its timeline. Nothing is retried automatically.

## Components

| Concern | Module | Notes |
|---|---|---|
| Action catalogue | `remediation/catalogue.py` | `collect_diagnostics` LOW · `rollout_restart`, `scale_replicas` (1–10) MEDIUM · `rollback_deployment` HIGH · anything else CRITICAL (never runs). Strict Pydantic params (`extra=forbid`). Each spec lists the signals it `fixes`. |
| Policy | `remediation/policy.py`, `policies/aegis/remediation.rego` | Same rules in Python and Rego; both must allow; fails closed. |
| Planner | `remediation/planner.py` | LLM output schema uses a `Literal` of catalogue names, so the model cannot even express another action. `sanitise_plan` re-validates, forces the target to the root-cause component, refuses out-of-scope targets, removes citations of unknown evidence, de-duplicates. Offline: compiled runbook steps first ([Runbook Compiler](knowledge.md#runbook-compiler-backendsrcaegisknowledgerunbook_compilerpy)), then the deterministic fault→action baseline (`FAULT_ACTIONS`). |
| RCI | `remediation/rci.py` | See below. |
| Warden client | `remediation/client.py` | Bearer service token; errors become `WardenError` (unreachable = 503). |
| Graph | `remediation/graph.py` | Nodes above. Thread id stored on each proposal (`plan_thread`). |
| API | `api/routers/actions.py` | See below. |
| Verification | `remediation/verify.py` | See below. |
| Report | `remediation/report.py` | Facts are deterministic; unknown `EV-` keys in the narrative become `[unverified]`. |

## Remediation Confidence Index

A 0–100 score of how likely *this action* is to resolve *this incident*, always shown with its components:

| Component | Weight | Value |
|---|---|---|
| diagnosis | 0.35 | root-cause confidence; halved unless the hypothesis survived the Tribunal |
| fit | 0.20 | 1.0 if both the cited runbook and the standard response list it, 0.7 if one does, 0.2 otherwise |
| risk | 0.15 | LOW 1.0 · MEDIUM 0.75 · HIGH 0.45 · CRITICAL 0 |
| preflight | 0.20 | 1.0 passed · 0.5 not yet run (or Warden unreachable) · 0 failed (and the score is capped at 20) |
| history | 0.10 | Laplace-smoothed success rate of this action for this fault class in validated memory |

Bands: high ≥ 75, medium ≥ 50, low below. The weights are fixed and documented, not learned; there is not yet
enough labelled history to fit them.

## Approval

* Role per tier (`security/rbac.py`): LOW → responder, MEDIUM → approver, HIGH → admin with `authorise_high` and a
  reason of 10+ characters. This matches the Warden policy, except that AEGIS also asks a human for LOW actions.
* The approver sends back the **action digest** (`sha256` of proposal key, action, target, params and the pre-flight
  state digest). If anything changed since they looked, approval is refused (409).
* Approvals expire after `AEGIS_APPROVAL_TTL_MINUTES` (15). `POST /actions/{key}/preflight` refreshes the pre-flight
  and the window.
* Approving one proposal marks the plan's others `not_selected`. Rejecting ends the plan (incident escalated).
* Every decision is an `approvals` row, a timeline event and an audit-chain record. A redelivered approval job is
  ignored unless the graph is still waiting at `await_approval`, so a decision is never acted on twice.

## Recovery verification

After execution the verifier waits `AEGIS_RECOVERY_WINDOW_S` (120 s). It ignores the first half of the window (the
action's own disruption, such as a restart) and judges the second half. For each signal in the action's `fixes`, it
collects the signal through the catalogue, records it in the Evidence Ledger, and compares the recent points with the
median of the 30 minutes **before the incident began**. The band is `max(threshold × robust σ, practical floor)`,
with the same floors the Sentinel uses. A signal counts as recovered when at most 20 % of the judged points (and not
the last one) are outside the band on its "worse" side. For a bounded resource with a saturation level (the DB
pool, at 0.99), a point at capacity is always bad, whatever the band: in the live demonstration the pre-incident
window overlapped an earlier fault and widened the pool band beyond the metric's whole range.

* **verified:** every signal that was degraded at diagnosis has recovered, and none is degraded now. The incident
  is resolved.
* **failed:** a signal is still degraded. The incident is escalated, with rollback offered if the executor left a
  rollback record.
* **inconclusive:** not enough data to decide. The incident is escalated; AEGIS does not guess.

## Executors

* `dryrun` (default outside Compose): records what it would do. Used by the tests.
* `compose`: **local simulation**. A rollout restart is Meridian's `/admin/restart` (drops leaked connections and
  memory). Scaling and rollback are reported as unsupported. Results carry `"simulated": true`, which the report and
  UI show.
* `kubernetes`: patches Deployments through a namespace-scoped ServiceAccount, uses server-side dry run, and rolls
  back by revision.

## API

| Method | Path | Role |
|---|---|---|
| GET | `/api/v1/incidents/{key}/actions` | any |
| GET | `/api/v1/actions/{key}` | any (includes `action_digest`, `required_role`, RCI components, pre-flight checks) |
| POST | `/api/v1/incidents/{key}/remediate` | responder |
| POST | `/api/v1/actions/{key}/preflight` | responder |
| POST | `/api/v1/actions/{key}/approve` `{action_digest, reason, authorise_high}` | by tier |
| POST | `/api/v1/actions/{key}/reject` `{reason}` | responder |
| POST | `/api/v1/actions/{key}/rollback` `{reason}` | approver |
| GET | `/api/v1/incidents/{key}/reports` | any |
| GET | `/api/v1/system/warden` | any |
