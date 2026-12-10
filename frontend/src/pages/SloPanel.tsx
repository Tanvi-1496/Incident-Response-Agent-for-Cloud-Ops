import { Panel } from "@/components/ui/Panel";
import { Badge, type Tone } from "@/components/ui/Badge";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { useSlo } from "@/lib/api/hooks";
import type { SloRow } from "@/lib/api/types";
import { cn } from "@/lib/cn";

const LEVEL: Record<SloRow["level"], { tone: Tone; label: string }> = {
  page: { tone: "critical", label: "fast burn" },
  ticket: { tone: "warning", label: "slow burn" },
  ok: { tone: "healthy", label: "within budget" },
  no_data: { tone: "neutral", label: "no data" },
};

const SHOWN = ["5m", "1h", "6h", "1d", "3d"];

function fmtBurn(b: number | null | undefined): string {
  if (b === null || b === undefined) return "—";
  return b >= 10 ? b.toFixed(0) : b.toFixed(1);
}

/** Exhaustion is forecast in days: an hour-level figure would suggest a precision the model does not have. */
export function fmtExhaustion(s: number | null): string {
  if (s === null) return "not burning";
  if (s <= 0) return "exhausted";
  const d = s / 86400;
  if (d < 1) return `< 1 day`;
  return `~${Math.round(d)} days`;
}

/** Error budgets: multi-window burn rates (Google SRE workbook) and when the budget runs out at the current rate. */
export function SloPanel() {
  const q = useSlo();
  return (
    <Panel title="SLO error budgets" meta="burn rate 1 = budget lasts exactly the period">
      {q.isLoading ? (
        <Skeleton className="h-24" />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => void q.refetch()} />
      ) : !q.data?.length ? (
        <EmptyState title="No SLOs defined" description="SLOs are defined in aegis.slo.forecast." />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <caption className="sr-only">SLO burn rates by window, remaining error budget and exhaustion forecast</caption>
            <thead>
              <tr className="label-micro text-left">
                <th className="py-1 pr-3 font-normal">SLO</th>
                <th className="py-1 pr-3 font-normal">State</th>
                {SHOWN.map((w) => (
                  <th key={w} className="py-1 pr-3 text-right font-normal">burn {w}</th>
                ))}
                <th className="py-1 pr-3 text-right font-normal">Budget left</th>
                <th className="py-1 text-right font-normal">Exhausted in</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line/50">
              {q.data.map((r) => (
                <tr key={r.slo} title={r.reason}>
                  <td className="py-1.5 pr-3">
                    <span className="font-mono text-ink">{r.slo}</span>
                    <span className="ml-2 text-ink-3">{(r.objective * 100).toFixed(1)}% / {r.period_days}d</span>
                  </td>
                  <td className="py-1.5 pr-3">
                    <Badge tone={LEVEL[r.level].tone}>{LEVEL[r.level].label}</Badge>
                  </td>
                  {SHOWN.map((w) => (
                    <td key={w} className={cn("py-1.5 pr-3 text-right font-mono tabular-nums", (r.burn[w] ?? 0) >= 1 && "text-warning")}>
                      {fmtBurn(r.burn[w])}
                    </td>
                  ))}
                  <td className="py-1.5 pr-3 text-right font-mono tabular-nums">
                    {r.budget_remaining === null ? "—" : `${Math.round(r.budget_remaining * 100)}%`}
                  </td>
                  <td className="py-1.5 text-right font-mono">{r.level === "no_data" ? "—" : fmtExhaustion(r.exhaustion_s)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}
