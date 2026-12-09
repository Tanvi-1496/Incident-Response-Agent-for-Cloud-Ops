import { useMemo } from "react";
import { useQueries } from "@tanstack/react-query";
import { Panel } from "@/components/ui/Panel";
import { EmptyState, Skeleton } from "@/components/ui/States";
import { EChart } from "@/components/charts/EChart";
import { token } from "@/components/charts/echarts";
import { api } from "@/lib/api/client";
import type { Evidence, EvidenceDetail } from "@/lib/api/types";

const ORDER = ["error_ratio", "latency_p95", "db_pool_utilisation", "request_rate", "cpu_usage", "memory_rss"];

/** Synchronised charts built from metric evidence: the chart *is* the evidence, so each carries its key. */
export function Seismograph({ evidence, onEvidence }: { evidence: Evidence[] | undefined; onEvidence: (k: string) => void }) {
  const metrics = useMemo(() => {
    const latest = new Map<string, Evidence>();
    for (const e of evidence ?? []) {
      if (e.kind !== "metric" || !e.template || !ORDER.includes(e.template)) continue;
      if (e.captured_by === "verification") continue; // recovery checks have their own panel in the docket
      const k = `${e.template}:${String(e.params.service ?? "")}`;
      if (!latest.has(k)) latest.set(k, e);
    }
    return [...latest.values()]
      .sort((a, b) => (a.verdict === "degraded" ? 0 : 1) - (b.verdict === "degraded" ? 0 : 1) || ORDER.indexOf(a.template!) - ORDER.indexOf(b.template!))
      .slice(0, 4);
  }, [evidence]);
  const details = useQueries({
    queries: metrics.map((e) => ({
      queryKey: ["evidence", e.key],
      queryFn: () => api<EvidenceDetail>(`/evidence/${e.key}`),
      staleTime: Infinity,
    })),
  });
  const signal = token("--color-signal", "#c8f25a");
  const critical = token("--color-critical", "#f2683f");
  const copper = token("--color-copper", "#d08a5c");
  const ink3 = token("--color-ink-3", "#8c8878");
  const line = token("--color-line", "#3a3d33");

  return (
    <Panel title="Seismograph" meta="metric evidence; dashed line = investigation anchor">
      {!evidence ? <Skeleton className="h-40" /> : metrics.length === 0 ? (
        <EmptyState title="No metric evidence yet" description="Charts appear as the Infrastructure agent records metrics." />
      ) : (
        <div className="flex flex-col gap-2">
          {metrics.map((e, i) => {
            const d = details[i]?.data;
            const anchor = typeof e.params.anchor === "string" ? Date.parse(e.params.anchor) : null;
            const option = {
              animation: false,
              grid: { left: 48, right: 12, top: 8, bottom: 20 },
              tooltip: { trigger: "axis" },
              xAxis: { type: "time", axisLine: { lineStyle: { color: line } }, axisLabel: { color: ink3, fontSize: 10 } },
              yAxis: { type: "value", scale: true, splitLine: { lineStyle: { color: line, opacity: 0.4 } }, axisLabel: { color: ink3, fontSize: 10 } },
              series: (d?.result.series ?? []).slice(0, 3).map((s, j) => ({
                type: "line",
                name: Object.values(s.labels).join(" "),
                showSymbol: false,
                lineStyle: { width: 1.5 },
                color: e.verdict === "degraded" && j === 0 ? critical : j === 0 ? signal : copper,
                data: s.points.map(([t, v]) => [t * 1000, v]),
                markLine: anchor && j === 0
                  ? { symbol: "none", silent: true, lineStyle: { color: ink3, type: "dashed" }, data: [{ xAxis: anchor }], label: { show: false } }
                  : undefined,
              })),
            };
            return (
              <figure key={e.key} className="m-0">
                <figcaption className="flex items-start gap-2 text-xs">
                  <button type="button" className="shrink-0 whitespace-nowrap font-mono text-ink-2 hover:text-signal" onClick={() => onEvidence(e.key)}>{e.key}</button>
                  <span className={e.verdict === "degraded" ? "text-critical" : "text-ink-3"}>{e.summary}</span>
                </figcaption>
                {d ? <EChart option={option} group="seismograph" height={110} ariaLabel={e.summary} /> : <Skeleton className="h-[110px]" />}
              </figure>
            );
          })}
        </div>
      )}
    </Panel>
  );
}
