import { useEffect } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./client";
import { stream } from "@/lib/sse";
import type {
  CompiledRunbook,
  SloRow,
  Action, AgentRun, AnalyticsSummary, BlastRadius, DecisionGraph, Topology, Evidence, EvidenceDetail, Hypothesis, Incident, IncidentEvent, Page,
  ReplayResult, Report, HypothesisRow, RcaSummary, Policies, AuditRecord, AuditVerify, UserRow, SystemStatus,
  TelemetryResult,
  TelemetryTemplate,
  KnowledgeDoc,
  KnowledgeDocSummary,
  KnowledgeSearch,
  MemoryRow,
  ChangeRow,
  ProvingBatch,
  ProvingRunRow,
} from "./types";

export const qk = {
  incidents: (filter: Record<string, unknown>) => ["incidents", filter] as const,
  incident: (key: string) => ["incident", key] as const,
  part: (key: string, part: string) => ["incident", key, part] as const,
  evidence: (ekey: string) => ["evidence", ekey] as const,
};

export function useIncidents(filter: {
  state?: "open" | "closed" | "all"; q?: string; status?: string[]; severity?: string[]; fault_class?: string;
}) {
  return useQuery({
    queryKey: qk.incidents(filter),
    queryFn: () => api<Page<Incident>>("/incidents", { query: { ...filter, limit: 200 } }),
  });
}

export function useRcaHypotheses(f: { status?: string; fault_class?: string; root_cause_only?: boolean }) {
  return useQuery({ queryKey: ["rca", "hypotheses", f], queryFn: () => api<HypothesisRow[]>("/rca/hypotheses", { query: { ...f, limit: 500 } }) });
}
export const useRcaSummary = () => useQuery({ queryKey: ["rca", "summary"], queryFn: () => api<RcaSummary>("/rca/summary") });
export const usePolicies = () => useQuery({ queryKey: ["policies"], queryFn: () => api<Policies>("/policies"), staleTime: 300_000 });
export const useSystemStatus = () =>
  useQuery({ queryKey: ["system", "status"], queryFn: () => api<SystemStatus>("/system/status"), refetchInterval: 30_000 });
export const useUsers = (enabled: boolean) => useQuery({ queryKey: ["users"], queryFn: () => api<UserRow[]>("/users"), enabled });
export function useAudit(f: { action?: string; subject?: string }, enabled: boolean) {
  return useQuery({ queryKey: ["audit", f], queryFn: () => api<AuditRecord[]>("/audit", { query: { ...f, limit: 200 } }), enabled });
}
export function useAuditVerify() {
  return useMutation({ mutationFn: () => api<AuditVerify>("/audit/verify") });
}
export function useCreateUser() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (u: { username: string; display_name: string; role: string; password: string }) =>
      api<UserRow>("/users", { method: "POST", body: u }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["users"] }),
  });
}

export function useTopology() {
  return useQuery({ queryKey: ["topology"], queryFn: () => api<Topology>("/topology"), retry: false });
}

export function useTopologyRefresh() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api<Topology>("/topology/refresh", { method: "POST" }),
    onSuccess: (t) => qc.setQueryData(["topology"], t),
  });
}

export const useBlastRadius = (key: string) => usePart<BlastRadius>(key, "blast-radius");

export function useAnalytics(days: number) {
  return useQuery({
    queryKey: ["analytics", days],
    queryFn: () => api<AnalyticsSummary>("/analytics/summary", { query: { days } }),
  });
}

export function useIncident(key: string) {
  return useQuery({ queryKey: qk.incident(key), queryFn: () => api<Incident>(`/incidents/${key}`) });
}

function usePart<T>(key: string, part: string) {
  // No request until an incident is known (e.g. the Agents page while the incident list is still loading).
  return useQuery({ queryKey: qk.part(key, part), queryFn: () => api<T>(`/incidents/${key}/${part}`), enabled: key !== "" });
}

export const useEvents = (key: string) => usePart<IncidentEvent[]>(key, "events");
export const useHypotheses = (key: string) => usePart<Hypothesis[]>(key, "hypotheses");
export const useEvidence = (key: string) => usePart<Evidence[]>(key, "evidence");
export const useAgentRuns = (key: string) => usePart<AgentRun[]>(key, "agents");
export const useActions = (key: string) => usePart<Action[]>(key, "actions");
export const useReports = (key: string) => usePart<Report[]>(key, "reports");
export const useDecisionGraph = (key: string) => usePart<DecisionGraph>(key, "decision-graph");

export function useEvidenceDetail(ekey: string | null) {
  return useQuery({
    queryKey: qk.evidence(ekey ?? ""),
    queryFn: () => api<EvidenceDetail>(`/evidence/${ekey}`),
    enabled: !!ekey,
    staleTime: Infinity, // stored evidence never changes
  });
}

/** Actions awaiting a decision, across open incidents (the Approval Center queue). */
export function usePendingApprovals() {
  return useQuery({
    queryKey: ["approvals"],
    queryFn: async () => {
      const page = await api<Page<Incident>>("/incidents", { query: { status: ["approval_pending"], limit: 100 } });
      const lists = await Promise.all(
        page.items.map(async (inc) => (await api<Action[]>(`/incidents/${inc.key}/actions`)).map((a) => ({ incident: inc, action: a }))),
      );
      return lists.flat().filter((x) => x.action.status === "approval_pending");
    },
  });
}

export function useReplay() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (ekey: string) => api<ReplayResult>(`/evidence/${ekey}/replay`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["incident"] }),
  });
}

export function useDecision(incidentKey: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { action: Action; decision: "approve" | "reject"; reason: string; authoriseHigh?: boolean }) =>
      api<Action>(`/actions/${v.action.key}/${v.decision}`, {
        method: "POST",
        body:
          v.decision === "approve"
            ? { action_digest: v.action.action_digest, reason: v.reason, authorise_high: !!v.authoriseHigh }
            : { reason: v.reason },
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: qk.incident(incidentKey) });
      void qc.invalidateQueries({ queryKey: ["approvals"] });
      void qc.invalidateQueries({ queryKey: ["analytics"] });
      void qc.invalidateQueries({ queryKey: ["topology"] });
      void qc.invalidateQueries({ queryKey: ["rca"] });
      void qc.invalidateQueries({ queryKey: ["incidents"] });
    },
  });
}

export function useIncidentCommand(incidentKey: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (path: "acknowledge" | "investigate" | "remediate") =>
      api<unknown>(`/incidents/${incidentKey}/${path}`, { method: "POST" }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: qk.incident(incidentKey) }),
  });
}

/**
 * Keep queries fresh from the SSE stream: any event naming an incident refetches that incident's data.
 * The stream is a hint; the API remains the source of truth.
 */
export function useLiveInvalidation() {
  const qc = useQueryClient();
  useEffect(() => {
    // Coalesce bursts (an investigation emits dozens of events a second) into one refetch per 750 ms.
    const pending = new Set<string>();
    let timer: ReturnType<typeof setTimeout> | null = null;
    const flush = () => {
      timer = null;
      for (const k of pending) {
        void qc.invalidateQueries({ queryKey: k === "*" ? ["incident"] : qk.incident(k) });
      }
      pending.clear();
      void qc.invalidateQueries({ queryKey: ["incidents"] });
      void qc.invalidateQueries({ queryKey: ["approvals"] });
      void qc.invalidateQueries({ queryKey: ["analytics"] });
      void qc.invalidateQueries({ queryKey: ["topology"] });
      void qc.invalidateQueries({ queryKey: ["rca"] });
    };
    const unsubscribe = stream.subscribe((e) => {
      const key = (e.data.incident ?? e.data.key) as string | undefined;
      pending.add(typeof key === "string" && key.startsWith("INC-") ? key : "*");
      timer ??= setTimeout(flush, 750);
    });
    return () => {
      unsubscribe();
      if (timer) clearTimeout(timer);
    };
  }, [qc]);
}

// ---- telemetry explorer ----
export function useTelemetryCatalogue() {
  return useQuery({ queryKey: ["telemetry", "catalogue"], queryFn: () => api<TelemetryTemplate[]>("/telemetry/catalogue"), staleTime: Infinity });
}

export function useTelemetryServices() {
  return useQuery({ queryKey: ["telemetry", "services"], queryFn: () => api<string[]>("/telemetry/services"), staleTime: 60_000, retry: false });
}

export interface TelemetryParams {
  template: string;
  service: string;
  minutes: number;
  text?: string;
}

export function useTelemetryQuery(p: TelemetryParams | null, refetchMs = 30_000) {
  return useQuery({
    queryKey: ["telemetry", "query", p],
    queryFn: () =>
      api<TelemetryResult>("/telemetry/query", {
        query: { template: p!.template, service: p!.service, minutes: String(p!.minutes), ...(p!.text ? { text: p!.text } : {}) },
      }),
    enabled: p !== null,
    refetchInterval: refetchMs,
    retry: false,
  });
}

// ---- knowledge ----
export function useKnowledgeSearch(q: string, kind: string) {
  return useQuery({
    queryKey: ["knowledge", "search", q, kind],
    queryFn: () => api<KnowledgeSearch>("/knowledge/search", { query: { q, ...(kind ? { kind } : {}) } }),
    enabled: q.length >= 2,
    retry: false,
  });
}

export function useCompiledRunbooks() {
  return useQuery({ queryKey: ["knowledge", "compiled"], queryFn: () => api<CompiledRunbook[]>("/knowledge/runbooks/compiled") });
}

export function useKnowledgeDocs() {
  return useQuery({ queryKey: ["knowledge", "docs"], queryFn: () => api<KnowledgeDocSummary[]>("/knowledge/documents"), retry: false });
}

export function useKnowledgeDoc(id: string | null) {
  return useQuery({
    queryKey: ["knowledge", "doc", id],
    queryFn: () => api<KnowledgeDoc>(`/knowledge/documents/${encodeURIComponent(id!)}`),
    enabled: id !== null,
  });
}

export function useMemory() {
  return useQuery({ queryKey: ["knowledge", "memory"], queryFn: () => api<MemoryRow[]>("/knowledge/memory") });
}

// ---- change intelligence ----
export function useChanges(hours: number, service?: string) {
  return useQuery({
    queryKey: ["changes", hours, service ?? ""],
    queryFn: () => api<ChangeRow[]>("/changes", { query: { hours, ...(service ? { service } : {}) } }),
    refetchInterval: 60_000,
  });
}

export function useProvingBatches() {
  return useQuery({ queryKey: ["proving", "batches"], queryFn: () => api<ProvingBatch[]>("/proving/batches") });
}

export function useProvingRuns(batch: string | undefined) {
  return useQuery({
    queryKey: ["proving", "runs", batch],
    queryFn: () => api<ProvingRunRow[]>(`/proving/batches/${encodeURIComponent(batch ?? "")}`),
    enabled: !!batch,
  });
}

export function useSlo() {
  return useQuery({ queryKey: ["slo"], queryFn: () => api<SloRow[]>("/slo"), refetchInterval: 60_000 });
}
