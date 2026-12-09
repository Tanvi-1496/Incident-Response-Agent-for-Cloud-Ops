import { Panel } from "@/components/ui/Panel";
import { Badge, type Tone } from "@/components/ui/Badge";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { useChanges } from "@/lib/api/hooks";
import type { ChangeRow } from "@/lib/api/types";
import { fmtDateTime } from "@/lib/format";

const TONE: Record<ChangeRow["kind"], Tone> = {
  deployment: "copper",
  image: "copper",
  config: "warning",
  scale: "info",
  remediation: "signal",
};

const SOURCE: Record<string, string> = {
  "prometheus:build_info": "detected from build_info",
  "aegis-warden": "AEGIS action",
  webhook: "CI/CD webhook",
  manual: "recorded by hand",
};

/** What changed, from every source: telemetry-detected deployments, CI/CD, people, and AEGIS's own actions. */
export function ChangeLog({ hours = 24, service, limit = 12 }: { hours?: number; service?: string; limit?: number }) {
  const q = useChanges(hours, service);
  return (
    <Panel title="Recent changes" meta={q.data ? `${q.data.length} in the last ${hours} h` : undefined}>
      {q.isLoading ? (
        <Skeleton className="h-24" />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !q.data?.length ? (
        <EmptyState
          title="No recorded changes"
          description="Deployments appear when a service reports a new build version, when CI/CD posts to the change webhook, or when AEGIS acts."
        />
      ) : (
        <ol className="flex flex-col divide-y divide-line/50 text-xs" aria-label="Changes, newest first">
          {q.data.slice(0, limit).map((c) => (
            <li key={`${c.ts}-${c.target}-${c.revision ?? ""}`} className="flex flex-wrap items-center gap-2 py-1.5">
              <time className="w-32 shrink-0 font-mono text-ink-3">{fmtDateTime(c.ts)}</time>
              <Badge tone={TONE[c.kind]}>{c.kind}</Badge>
              <span className="font-mono text-ink">{c.target}</span>
              <span className="min-w-0 flex-1 text-ink-2">{c.summary}</span>
              <span className="text-ink-3">{SOURCE[c.source] ?? c.source}</span>
            </li>
          ))}
        </ol>
      )}
    </Panel>
  );
}
