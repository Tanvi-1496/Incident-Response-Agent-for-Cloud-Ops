/** Response shapes of the AEGIS API (backend/src/aegis/api/routers). Keep in step with the Pydantic models. */
import type { IncidentStatus } from "@/lib/domain";
import type { Severity } from "@/components/ui/Badge";

export interface Page<T> {
  items: T[];
  total: number;
}

export interface UserRef {
  id: string;
  username: string;
  display_name: string;
  role: string;
}

export interface Incident {
  id: string;
  key: string;
  title: string;
  summary: string | null;
  status: IncidentStatus;
  severity: Severity;
  service: string | null;
  namespace: string | null;
  fault_class: string | null;
  mode: string;
  owner: UserRef | null;
  detected_at: string;
  acknowledged_at: string | null;
  resolved_at: string | null;
  tokens_used: number;
  cost_usd: number;
  alert_count: number;
  updated_at: string;
  budget_tokens: number;
}

export interface IncidentEvent {
  id: number;
  ts: string;
  kind: string;
  actor: string;
  summary: string;
  payload: Record<string, unknown>;
}

export interface FalsificationTest {
  id: string;
  template: string;
  params: Record<string, unknown>;
  expectation: Record<string, unknown>;
  rationale: string;
  outcome: "pending" | "survived" | "refuted" | "inconclusive" | string;
  observed: Record<string, unknown> | null;
  evidence_key: string | null;
  weight: number;
}

export interface Hypothesis {
  id: string;
  label: string;
  round: number;
  title: string;
  statement: string;
  fault_class: string;
  component: string;
  prior: number;
  confidence: number;
  status: "proposed" | "survived" | "refuted" | "inconclusive" | string;
  relation: "supported_cause" | "correlated_with" | string;
  supporting: string[];
  contradicting: string[];
  reasoning: string;
  is_root_cause: boolean;
  tests: FalsificationTest[];
}

export interface Evidence {
  key: string;
  kind: string;
  source: string;
  template: string | null;
  query: string;
  params: Record<string, unknown>;
  window_start: string | null;
  window_end: string | null;
  summary: string;
  verdict: string;
  captured_by: string;
  captured_at: string;
  result_digest: string;
  replay_count: number;
  last_replay_digest: string | null;
  last_replayed_at: string | null;
}


export interface EvidenceDetail extends Evidence {
  result: {
    series?: { labels: Record<string, string>; points: [number, number][] }[];
    [k: string]: unknown;
  };
}

export interface ReplayResult {
  key: string;
  original_digest: string;
  replay_digest: string;
  match: boolean;
  summary_then: string;
  summary_now: string;
  replayed_at: string;
}

export interface ToolCall {
  tool: string;
  args: Record<string, unknown>;
  status: string;
  duration_ms: number;
  evidence_key: string | null;
  error: string | null;
  ts: string;
}

export interface LLMCall {
  provider: string;
  model: string;
  tokens_in: number;
  tokens_out: number;
  latency_ms: number;
  cost_usd: number;
  ok: boolean;
  error: string | null;
  fallback_from: string | null;
  ts: string;
}

export interface AgentRun {
  id: string;
  agent: string;
  status: string;
  round: number;
  started_at: string;
  ended_at: string | null;
  tokens_in: number;
  tokens_out: number;
  cost_usd: number;
  provider: string | null;
  model: string | null;
  retries: number;
  error: string | null;
  output_summary: string | null;
  tool_calls: ToolCall[];
  llm_calls: LLMCall[];
}

export interface RciComponent {
  name: string;
  value: number;
  weight: number;
  reason: string;
}

export interface PreflightCheck {
  name: string;
  ok: boolean;
  detail: string;
}

export interface Action {
  key: string;
  action_type: string;
  title: string;
  target: { namespace: string; name: string };
  params: Record<string, unknown>;
  rationale: string;
  expected_benefit: string;
  side_effects: string;
  reversible: boolean;
  evidence: string[];
  rank: number;
  risk_tier: "LOW" | "MEDIUM" | "HIGH" | "CRITICAL" | null;
  required_role: string | null;
  rci: { score: number; band: string; components: RciComponent[] } | null;
  status: string;
  preflight: {
    ok: boolean;
    checks: PreflightCheck[];
    executor?: string;
    simulated?: boolean;
    error?: string;
    state_digest?: string | null;
  } | null;
  precondition_hash: string | null;
  approval_expires_at: string | null;
  action_digest: string;
  result: {
    execution?: Record<string, unknown>;
    verification?: Verification;
    rolled_back?: Record<string, unknown>;
  } | null;
  rollback: Record<string, unknown> | null;
  executed_at: string | null;
  created_at: string;
}

export interface SignalVerdict {
  signal: string;
  status: string;
  baseline: number | null;
  recent: number | null;
  band: number | null;
  bad_fraction: number | null;
  was_degraded: boolean;
  evidence: string | null;
  detail: string;
}

export interface Verification {
  outcome: "verified" | "failed" | "inconclusive";
  signals: SignalVerdict[];
  settle_from: string;
  judged_at: string;
}

export interface Report {
  id: string;
  kind: string;
  markdown: string;
  data: Record<string, unknown>;
  created_at: string;
}

export interface GraphNode {
  id: string;
  type: "agent" | "evidence" | "hypothesis" | "test" | "action";
  label: string;
  [k: string]: unknown;
}

export interface DecisionGraph {
  incident: string;
  nodes: GraphNode[];
  edges: { source: string; target: string; relation: string }[];
}

export interface DurationStat {
  n: number;
  median_s: number | null;
  p90_s: number | null;
}

export interface AgentStat {
  agent: string;
  runs: number;
  failed: number;
  median_ms: number | null;
  tokens: number;
  cost_usd: number;
  providers: Record<string, number>;
}

export interface AnalyticsSummary {
  window_days: number;
  since: string;
  generated_at: string;
  open_total: number;
  open_by_status: Record<string, number>;
  open_by_severity: Record<string, number>;
  detected: number;
  resolved: number;
  escalated: number;
  by_mode: Record<string, number>;
  by_fault_class: Record<string, number>;
  mtta: DurationStat;
  mttr: DurationStat;
  time_to_detect: DurationStat;
  root_cause_rate: number | null;
  hypotheses: Record<string, number>;
  actions_by_status: Record<string, number>;
  verification: Record<string, number>;
  agents: AgentStat[];
  tokens: number;
  cost_usd: number;
  daily: { day: string; detected: number; resolved: number }[];
}

export interface TopologyIncident {
  key: string;
  status: string;
  severity: string;
  title: string;
}

export interface Topology {
  captured_at: string;
  source: string;
  services: { service: string; open_incidents: TopologyIncident[] }[];
  edges: { caller: string; callee: string; calls: number }[];
}

export interface Impacted {
  service: string;
  hops: number;
  alerts: string[];
  open_incidents: string[];
}

export interface BlastRadius {
  incident: string;
  service: string | null;
  captured_at: string | null;
  dependants: Impacted[];
  dependencies: Impacted[];
}

export interface HypothesisRow {
  incident: string;
  incident_title: string;
  incident_status: string;
  label: string;
  title: string;
  fault_class: string;
  component: string;
  status: string;
  relation: string;
  prior: number;
  confidence: number;
  is_root_cause: boolean;
  tests: { template: string; outcome: string; evidence: string | null }[];
}

export interface RcaSummary {
  hypotheses: number;
  incidents: number;
  faults: { fault_class: string; hypotheses: number; by_status: Record<string, number>; named_root_cause: number; operator: Record<string, number> }[];
  tests: { template: string; runs: number; by_outcome: Record<string, number> }[];
}

export interface ActionPolicy {
  name: string;
  title: string;
  tier: string;
  required_role: string | null;
  description: string;
  side_effects: string;
  reversible: boolean;
  fixes: string[];
  params_schema: { properties?: Record<string, { type?: string; minimum?: number; maximum?: number; description?: string }> };
}

export interface Policies {
  actions: ActionPolicy[];
  approval_ttl_minutes: number;
  high_risk_rules: string[];
  namespaces: string[];
  services: string[];
  executor: string;
  opa_enforced: boolean;
  auto_plan_remediation: boolean;
  recovery_window_s: number;
  guarantees: string[];
}

export interface AuditRecord {
  id: number;
  ts: string;
  actor: string;
  action: string;
  subject: string;
  payload: Record<string, unknown>;
  prev_hash: string;
  hash: string;
}

export interface AuditVerify {
  ok: boolean;
  records: number;
  first_break_id: number | null;
  reason: string | null;
  head: string | null;
}

export interface UserRow {
  id: string;
  username: string;
  display_name: string;
  role: string;
  last_login_at?: string | null;
}

export interface SystemStatus {
  version: string;
  mode: string;
  llm_provider: string;
  llm_effective_provider: string;
  llm_fallback: string[];
  llm_models: Record<string, string>;
  telemetry_backend: string;
  kube_enabled: boolean;
  dependencies: { name: string; url: string; status: string; detail: string | null }[];
}

// ---- telemetry explorer (read-only catalogue queries) ----
export interface TelemetryTemplate {
  name: string;
  kind: "metric" | "log" | "trace";
  source: "prometheus" | "loki" | "jaeger";
  description: string;
  params: string[];
  unit: string;
  worse_when: string;
}

export interface TraceSummary {
  trace_id: string;
  root: string | null;
  duration_ms: number;
  services: string[];
  error_spans: unknown[];
}

export interface TelemetryResult {
  template: string;
  kind: TelemetryTemplate["kind"];
  source: TelemetryTemplate["source"];
  unit: string;
  backend: string;
  start: number;
  end: number;
  step_s: number;
  result: {
    type: "series" | "logs" | "traces";
    series?: { labels: Record<string, string>; points: [number, number][] }[];
    lines?: { ts: number; line: string; labels?: Record<string, string> }[];
    traces?: TraceSummary[];
    note?: string;
  };
}

// ---- knowledge ----
export interface KnowledgeCitation {
  doc_id: string;
  chunk_id: string;
  title: string;
  section: string;
  path: string;
  kind: string;
  score: number;
  snippet: string;
  synthetic: boolean;
  actions: string[];
}

export interface KnowledgeSearch {
  mode: string;
  index: { documents: number; chunks: number; embedder: string; reranker: string | null; store: string; collection: string };
  results: KnowledgeCitation[];
}

export interface KnowledgeDocSummary {
  id: string;
  title: string;
  kind: string;
  synthetic: boolean;
  services: string[];
  fault_classes: string[];
}

export interface KnowledgeDoc extends KnowledgeDocSummary {
  path: string;
  actions: string[];
  body: string;
}

export interface MemoryRow {
  incident: string;
  service: string | null;
  fault_class: string;
  root_cause: string;
  resolution: string;
  action_type: string | null;
  action_succeeded: boolean | null;
  confirmed_by: string | null;
  created_at: string;
}

// ---- change intelligence ----
export interface ChangeRow {
  ts: string;
  kind: "deployment" | "config" | "scale" | "image" | "remediation";
  namespace: string;
  target: string;
  revision: string | null;
  summary: string;
  details: Record<string, unknown>;
  source: string;
}

// ---------------------------------------------------------------- Proving Ground
export interface ProvingVariantSummary {
  scenarios: number;
  completed: number;
  errors: number;
  root_cause_accuracy: number | null;
  leading_accuracy: number | null;
  conclusion_rate: number | null;
  false_conclusions: number;
  service_accuracy: number | null;
  fault_accuracy: number | null;
  action_accuracy: number | null;
  brier: number | null;
  misattributions: number;
  median_duration_s: number | null;
}
export interface ProvingBatch {
  batch: string;
  finished_at: string | null;
  scenarios: number;
  providers: string[];
  summary: Record<string, ProvingVariantSummary>;
}
export interface ProvingRunRow {
  scenario: string;
  variant: string;
  status: string;
  ground_truth: { service: string; fault_class: string; actions?: string[] };
  scores: {
    service?: string | null;
    fault_class?: string | null;
    leading_correct?: boolean;
    concluded?: boolean;
    root_cause_correct?: boolean;
    false_conclusion?: boolean;
    confidence?: number | null;
    actions?: string[];
    action_correct?: boolean | null;
    outcome?: string;
    duration_s?: number | null;
    error?: string | null;
  };
  provider: string | null;
}

/** One SLO's multi-window burn rates, remaining error budget and exhaustion forecast (GET /slo). */
export interface SloRow {
  slo: string;
  service: string;
  objective: number;
  period_days: number;
  /** Burn rate per window ("5m" … "3d"); null when the window is not covered by data. */
  burn: Record<string, number | null>;
  level: "page" | "ticket" | "ok" | "no_data";
  budget_remaining: number | null;
  exhaustion_s: number | null;
  coverage_s: number;
  reason: string;
  description: string;
}

/** A runbook's aegis-action blocks, compiled and checked against the catalogue and policy (GET /knowledge/runbooks/compiled). */
export interface CompiledStep {
  id: string;
  order: number;
  action: string;
  params: Record<string, unknown>;
  when: string[];
  services: string[];
  why: string;
  verify: string[];
  tier: "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
  required_role: string | null;
}

export interface CompiledRunbook {
  id: string;
  path: string;
  title: string;
  ok: boolean;
  fault_classes: string[];
  services: string[];
  steps: CompiledStep[];
  errors: string[];
  notes: string[];
}
