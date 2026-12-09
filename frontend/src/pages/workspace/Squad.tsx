import { Panel } from "@/components/ui/Panel";
import { SkeletonLines, ErrorState, EmptyState } from "@/components/ui/States";
import { StatusGlyph, type Status } from "@/components/ui/StatusGlyph";
import type { AgentRun } from "@/lib/api/types";
import { fmtDuration, fmtNumber } from "@/lib/format";

const RUN_STATUS: Record<string, Status> = { running: "running", succeeded: "healthy", failed: "critical", skipped: "unknown" };

/** One lane per agent run, in the order they ran, with the tool calls each made. */
export function Squad({ runs, loading, error, onEvidence }: {
  runs: AgentRun[] | undefined;
  loading: boolean;
  error: unknown;
  onEvidence: (key: string) => void;
}) {
  return (
    <Panel title="Agent squad" meta={runs ? `${runs.length} runs` : undefined} className="h-full" bodyClassName="overflow-y-auto p-0">
      {error ? <ErrorState error={error} /> : loading ? <SkeletonLines lines={8} className="p-3" /> : !runs?.length ? (
        <EmptyState title="Waiting for the investigation" description="Agents appear here as they start." />
      ) : (
        <ol className="divide-y divide-line">
          {runs.map((r) => (
            <li key={r.id} className="px-3 py-2">
              <div className="flex items-center gap-2">
                <StatusGlyph status={RUN_STATUS[r.status] ?? "unknown"} label={r.status} />
                <span className="text-sm text-ink capitalize">{r.agent.replaceAll("_", " ")}</span>
                <span className="ml-auto font-mono text-micro text-ink-3">
                  {r.ended_at ? fmtDuration(r.started_at, r.ended_at) : "running"}
                </span>
              </div>
              {r.output_summary && <p className="mt-1 line-clamp-3 text-xs text-ink-2">{r.output_summary}</p>}
              <div className="mt-1 flex flex-wrap gap-x-3 font-mono text-micro text-ink-3">
                {r.provider && <span>{r.provider}{r.model && r.model !== r.provider ? ` · ${r.model}` : ""}</span>}
                {r.tokens_in + r.tokens_out > 0 && <span>{fmtNumber(r.tokens_in + r.tokens_out)} tok</span>}
                {r.retries > 0 && <span className="text-warning">{r.retries} retries</span>}
                {r.tool_calls.length > 0 && <span>{r.tool_calls.length} queries</span>}
              </div>
              {r.tool_calls.some((t) => t.evidence_key) && (
                <div className="mt-1 flex flex-wrap gap-1">
                  {r.tool_calls.filter((t) => t.evidence_key).slice(0, 8).map((t) => (
                    <button
                      key={t.evidence_key}
                      type="button"
                      onClick={() => onEvidence(t.evidence_key!)}
                      className="rounded-xs border border-line px-1 font-mono text-micro text-ink-2 hover:border-signal hover:text-signal"
                      title={t.tool}
                    >
                      {t.evidence_key}
                    </button>
                  ))}
                </div>
              )}
              {r.error && <p className="mt-1 text-xs text-critical">{r.error}</p>}
            </li>
          ))}
        </ol>
      )}
    </Panel>
  );
}
