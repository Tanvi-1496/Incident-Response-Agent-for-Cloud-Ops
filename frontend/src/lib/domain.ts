/**
 * Domain vocabulary shared with the backend (backend/src/aegis/incidents/lifecycle.py).
 * Keep the two in step; the API contract test in Phase 11 checks they match.
 */
export const LIFECYCLE = [
  "detected",
  "triaged",
  "investigating",
  "root_cause_identified",
  "remediation_proposed",
  "approval_pending",
  "executing",
  "verifying",
  "resolved",
] as const;

export const SIDE_STATES = ["suppressed", "escalated", "failed", "reopened"] as const;

export type HappyState = (typeof LIFECYCLE)[number];
export type IncidentStatus = HappyState | (typeof SIDE_STATES)[number];

export const STATUS_LABEL: Record<IncidentStatus, string> = {
  detected: "Detected",
  triaged: "Triaged",
  investigating: "Investigating",
  root_cause_identified: "Root cause identified",
  remediation_proposed: "Remediation proposed",
  approval_pending: "Approval pending",
  executing: "Executing",
  verifying: "Verifying",
  resolved: "Resolved",
  suppressed: "Suppressed",
  escalated: "Escalated",
  failed: "Failed",
  reopened: "Reopened",
};

export const AGENTS = [
  { id: "triage", name: "Triage", role: "Classifies, deduplicates and prioritises" },
  { id: "infrastructure", name: "Infrastructure", role: "Metrics, Kubernetes state, traces" },
  { id: "logs", name: "Log Intelligence", role: "Log templates, error patterns" },
  { id: "deployment", name: "Change Correlation", role: "Deployments and config changes" },
  { id: "rca", name: "Root Cause", role: "Ranked, evidence-cited hypotheses" },
  { id: "verification", name: "Verification", role: "Falsification tests, action checks" },
  { id: "remediation", name: "Remediation", role: "Typed, catalogued action proposals" },
  { id: "reporting", name: "Reporting", role: "Summaries and postmortems" },
] as const;

export type AgentId = (typeof AGENTS)[number]["id"];

export type DataMode = "live" | "demo" | "replay" | "offline";

export const MODE_LABEL: Record<DataMode, string> = {
  live: "Live",
  demo: "Demo · simulated workload",
  replay: "Replay",
  offline: "Offline reasoner",
};
