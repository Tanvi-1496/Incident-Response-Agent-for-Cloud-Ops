import type { IncidentStatus } from "./domain";
import type { Status } from "@/components/ui/StatusGlyph";

export function fmtTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toISOString().slice(11, 19);
}

export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toISOString().replace("T", " ").slice(0, 19) + " UTC";
}

/** "3m 12s" between two instants (or until now). */
export function fmtDuration(from: string, to?: string | null): string {
  const s = Math.max(0, Math.round(((to ? Date.parse(to) : Date.now()) - Date.parse(from)) / 1000));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m ${s % 60}s`;
  return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
}

/** "42s", "3m 12s", "2h 5m" from seconds; "—" when there is no value. */
export function fmtSeconds(s: number | null | undefined): string {
  if (s === null || s === undefined) return "—";
  const r = Math.round(s);
  if (r < 60) return `${r}s`;
  if (r < 3600) return `${Math.floor(r / 60)}m ${r % 60}s`;
  return `${Math.floor(r / 3600)}h ${Math.floor((r % 3600) / 60)}m`;
}

export function fmtNumber(n: number): string {
  return n.toLocaleString("en-GB");
}

export function statusGlyph(status: IncidentStatus): Status {
  if (status === "resolved" || status === "suppressed") return "resolved";
  if (status === "escalated" || status === "failed") return "critical";
  if (status === "approval_pending") return "warning";
  if (status === "investigating" || status === "executing" || status === "verifying" || status === "triaged") return "running";
  return "info";
}

export function verdictGlyph(verdict: string): Status {
  if (verdict === "degraded" || verdict === "refuted" || verdict === "failed") return "critical";
  if (verdict === "shifted" || verdict === "inconclusive" || verdict === "observed") return "warning";
  if (verdict === "survived" || verdict === "verified" || verdict === "recovered" || verdict === "normal") return "healthy";
  return "unknown";
}

export const humanise = (s: string) => s.replaceAll("_", " ");
