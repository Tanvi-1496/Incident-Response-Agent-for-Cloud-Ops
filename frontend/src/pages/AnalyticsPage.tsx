import { useMemo, useState } from "react";
import { Page } from "@/layout/Page";
import { Panel } from "@/components/ui/Panel";
import { Stat } from "@/components/ui/Stat";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { EChart } from "@/components/charts/EChart";
import { token } from "@/components/charts/echarts";
import { useAnalytics } from "@/lib/api/hooks";
import type { AnalyticsSummary } from "@/lib/api/types";
import { fmtSeconds, humanise } from "@/lib/format";

const WINDOWS = [7, 30, 90] as const;

function Breakdown({ title, data, empty }: { title: string; data: Record<string, number>; empty: string }) {
  const rows = Object.entries(data).sort((a, b) => b[1] - a[1]);
  const max = Math.max(1, ...rows.map(([, v]) => v));
  return (
    <Panel title={title}>
      {rows.length === 0 ? (
        <EmptyState title={empty} description="Nothing recorded in this window." />
      ) : (
        <ul className="flex flex-col gap-1.5 text-xs">
          {rows.map(([k, v]) => (
            <li key={k} className="grid grid-cols-[minmax(0,10rem)_1fr_3rem] items-center gap-2">
              <span className="truncate text-ink-2">{humanise(k)}</span>
              <span className="h-2 rounded-xs bg-signal/70" style={{ width: `${(v / max) * 100}%` }} aria-hidden />
              <span className="text-right font-mono text-ink">{v}</span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

function Daily({ a }: { a: AnalyticsSummary }) {
  const option = useMemo(() => {
    const ink3 = token("--color-ink-3", "#8c8878");
    const line = token("--color-line", "#3a3d33");
    return {
      animation: false,
      legend: { textStyle: { color: ink3, fontSize: 10 }, top: 0 },
      grid: { left: 32, right: 12, top: 24, bottom: 24 },
      tooltip: { trigger: "axis" },
      xAxis: { type: "category", data: a.daily.map((d) => d.day.slice(5)), axisLabel: { color: ink3, fontSize: 10 }, axisLine: { lineStyle: { color: line } } },
      yAxis: { type: "value", minInterval: 1, axisLabel: { color: ink3, fontSize: 10 }, splitLine: { lineStyle: { color: line, opacity: 0.4 } } },
      series: [
        { name: "detected", type: "bar", data: a.daily.map((d) => d.detected), color: token("--color-copper", "#d08a5c") },
        { name: "resolved", type: "bar", data: a.daily.map((d) => d.resolved), color: token("--color-signal", "#c8f25a") },
      ],
    };
  }, [a]);
  return <EChart option={option} height={200} ariaLabel="Incidents detected and resolved per day" />;
}

/** Operational analytics computed from stored records: medians and p90 with sample sizes, never invented zeros. */
export function AnalyticsPage() {
  const [days, setDays] = useState<number>(30);
  const q = useAnalytics(days);
  const a = q.data;
  return (
    <Page
      title="Analytics"
      lede="Computed from stored incidents, agent runs and actions. Durations are medians with their sample size; a dash means no samples."
      actions={
        <div className="flex gap-1" role="group" aria-label="Window">
          {WINDOWS.map((w) => (
            <button
              key={w}
              type="button"
              aria-pressed={days === w}
              onClick={() => setDays(w)}
              className={`h-7 rounded-xs border px-2 text-xs ${days === w ? "border-signal text-ink" : "border-line text-ink-3"}`}
            >
              {w} days
            </button>
          ))}
        </div>
      }
    >
      {q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !a ? (
        <Skeleton className="h-60" />
      ) : (
        <>
          <Panel title="Response">
            <div className="grid grid-cols-2 gap-4 md:grid-cols-3 lg:grid-cols-6">
              <Stat label="Detected" value={a.detected} />
              <Stat label="Resolved" value={a.resolved} />
              <Stat label="Escalated" value={a.escalated} />
              <Stat label="MTTA" value={fmtSeconds(a.mtta.median_s)} sampleSize={a.mtta.n} hint={a.mtta.p90_s !== null ? `p90 ${fmtSeconds(a.mtta.p90_s)}` : undefined} />
              <Stat label="MTTR" value={fmtSeconds(a.mttr.median_s)} sampleSize={a.mttr.n} hint={a.mttr.p90_s !== null ? `p90 ${fmtSeconds(a.mttr.p90_s)}` : undefined} />
              <Stat
                label="Root cause named"
                value={a.root_cause_rate === null ? "—" : `${Math.round(a.root_cause_rate * 100)} %`}
                hint="of resolved incidents"
              />
            </div>
          </Panel>
          <Panel title="Incidents per day">{a.daily.length ? <Daily a={a} /> : <EmptyState title="No incidents in this window" description="Nothing was detected." />}</Panel>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-4">
            <Breakdown title="Root causes" data={a.by_fault_class} empty="No named root causes" />
            <Breakdown title="Hypotheses by Tribunal verdict" data={a.hypotheses} empty="No hypotheses" />
            <Breakdown title="Actions by status" data={a.actions_by_status} empty="No actions" />
            <Breakdown title="Recovery verification" data={a.verification} empty="No verified actions" />
          </div>
          <Panel title="Agents" meta={`${a.tokens.toLocaleString()} tokens · $${a.cost_usd.toFixed(4)}`}>
            {a.agents.length === 0 ? (
              <EmptyState title="No agent runs" description="No investigation ran in this window." />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead className="text-left text-ink-3">
                    <tr>
                      <th className="py-1 pr-3 font-normal">Agent</th>
                      <th className="py-1 pr-3 text-right font-normal">Runs</th>
                      <th className="py-1 pr-3 text-right font-normal">Failed</th>
                      <th className="py-1 pr-3 text-right font-normal">Median</th>
                      <th className="py-1 pr-3 text-right font-normal">Tokens</th>
                      <th className="py-1 font-normal">Providers</th>
                    </tr>
                  </thead>
                  <tbody>
                    {a.agents.map((g) => (
                      <tr key={g.agent} className="border-t border-line/50">
                        <td className="py-1 pr-3 font-mono">{g.agent}</td>
                        <td className="py-1 pr-3 text-right font-mono">{g.runs}</td>
                        <td className={`py-1 pr-3 text-right font-mono ${g.failed ? "text-critical" : ""}`}>{g.failed}</td>
                        <td className="py-1 pr-3 text-right font-mono">{g.median_ms === null ? "—" : `${Math.round(g.median_ms)} ms`}</td>
                        <td className="py-1 pr-3 text-right font-mono">{g.tokens.toLocaleString()}</td>
                        <td className="py-1 text-ink-3">
                          {Object.entries(g.providers)
                            .map(([p, n]) => `${p} ×${n}`)
                            .join(", ")}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>
        </>
      )}
    </Page>
  );
}
