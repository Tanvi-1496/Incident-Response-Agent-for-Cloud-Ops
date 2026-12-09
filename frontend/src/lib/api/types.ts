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
