import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router";
import { Page } from "@/layout/Page";
import { Panel } from "@/components/ui/Panel";
import { Stat } from "@/components/ui/Stat";
import { Badge, SeverityBadge } from "@/components/ui/Badge";
import { DataTable, type Column } from "@/components/ui/DataTable";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { StatusGlyph } from "@/components/ui/StatusGlyph";
import { EChart } from "@/components/charts/EChart";
import { token } from "@/components/charts/echarts";
import { useAnalytics, useIncidents, usePendingApprovals } from "@/lib/api/hooks";
import type { AgentStat, Incident } from "@/lib/api/types";
import { STATUS_LABEL, type IncidentStatus } from "@/lib/domain";
import { fmtDuration, fmtNumber, fmtSeconds, humanise, statusGlyph, verdictGlyph } from "@/lib/format";
import { cn } from "@/lib/cn";
import { ChangeLog } from "./ChangeLog";
import { SloPanel } from "./SloPanel";

const WINDOWS = [1, 7, 30] as const;

const OPEN_COLUMNS: Column<Incident>[] = [
  { key: "key", header: "Incident", cell: (i) => <span className="font-mono whitespace-nowrap text-ink">{i.key}</span> },
  { key: "sev", header: "Sev", cell: (i) => <SeverityBadge severity={i.severity} /> },
  {
    key: "status",
    header: "Status",
    cell: (i) => (
      <span className="flex items-center gap-1.5 whitespace-nowrap text-xs">
        <StatusGlyph status={statusGlyph(i.status as IncidentStatus)} label={i.status} />
        {STATUS_LABEL[i.status as IncidentStatus] ?? i.status}
      </span>
    ),
  },
  { key: "title", header: "Title", cell: (i) => <span className="line-clamp-1 text-ink-2">{i.title}</span> },
  { key: "age", header: "Open for", cell: (i) => fmtDuration(i.detected_at), numeric: true },
];

const AGENT_COLUMNS: Column<AgentStat>[] = [
  { key: "agent", header: "Agent", cell: (a) => <span className="font-mono">{a.agent}</span> },
  { key: "runs", header: "Runs", cell: (a) => a.runs, numeric: true },
  { key: "failed", header: "Failed", cell: (a) => <span className={a.failed ? "text-critical" : undefined}>{a.failed}</span>, numeric: true },
  { key: "ms", header: "Median", cell: (a) => (a.median_ms === null ? "—" : `${fmtNumber(Math.round(a.median_ms))} ms`), numeric: true },
  { key: "tokens", header: "Tokens", cell: (a) => fmtNumber(a.tokens), numeric: true },
  {
    key: "providers",
    header: "Reasoner",
    cell: (a) => <span className="font-mono text-micro text-ink-3">{Object.entries(a.providers).map(([p, n]) => `${p}×${n}`).join(" ")}</span>,
  },
];

/** The landing screen: what is open now, and how AEGIS has performed over the chosen window. */
export function CommandCenterPage() {
  const [days, setDays] = useState<number>(7);
  const a = useAnalytics(days);
  const open = useIncidents({ state: "open" });
  const approvals = usePendingApprovals();
  const navigate = useNavigate();
  const s = a.data;

  const chart = useMemo(() => {
    if (!s) return null;
    const ink3 = token("--color-ink-3", "#8a8577");
    const line = token("--color-line", "#2a2b26");
    return {
      animation: false,
      grid: { left: 28, right: 8, top: 24, bottom: 20 },
      legend: { top: 0, right: 0, textStyle: { color: ink3, fontSize: 11 }, itemWidth: 10, itemHeight: 6 },
      tooltip: { trigger: "axis" },
      xAxis: { type: "category", data: s.daily.map((d) => d.day.slice(5)), axisLabel: { color: ink3, fontSize: 10 }, axisLine: { lineStyle: { color: line } } },
      yAxis: { type: "value", minInterval: 1, axisLabel: { color: ink3, fontSize: 10 }, splitLine: { lineStyle: { color: line } } },
      series: [
        { name: "detected", type: "bar", data: s.daily.map((d) => d.detected), itemStyle: { color: token("--color-copper", "#d08a5c") } },
        { name: "resolved", type: "bar", data: s.daily.map((d) => d.resolved), itemStyle: { color: token("--color-healthy", "#6cc08c") } },
      ],
    };
  }, [s]);

  const pending = approvals.data?.length ?? 0;
  const verified = s?.verification.verified ?? 0;
  const judged = s ? Object.values(s.verification).reduce((x, y) => x + y, 0) : 0;

  return (
    <Page
      title="Command Center"
      lede="What needs attention now, and how detection, diagnosis and remediation have performed. Every figure is computed from stored records."
      actions={
        <div role="group" aria-label="Window" className="flex rounded-xs border border-line">
          {WINDOWS.map((d) => (
            <button
              key={d}
              type="button"
              aria-pressed={days === d}
              onClick={() => setDays(d)}
              className={cn("px-2.5 py-1 font-mono text-xs", days === d ? "bg-signal text-canvas" : "text-ink-2 hover:text-ink")}
            >
              {d === 1 ? "24h" : `${d}d`}
            </button>
          ))}
        </div>
      }
    >
      {a.error ? (
        <ErrorState error={a.error} onRetry={() => void a.refetch()} />
      ) : (
        <Panel>
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-6">
            <Stat label="Open incidents" value={s?.open_total ?? "—"} loading={!s} hint={s && Object.entries(s.open_by_severity).map(([k, v]) => `${k} ${v}`).join(" · ")} />
            <Stat label="Awaiting approval" value={approvals.isLoading ? "—" : pending} loading={approvals.isLoading} hint={pending ? <Link to="/approvals" className="text-signal underline">review</Link> : "none"} />
            <Stat label="MTTA" value={fmtSeconds(s?.mtta.median_s)} loading={!s} sampleSize={s?.mtta.n} hint={s?.mtta.p90_s != null ? `p90 ${fmtSeconds(s.mtta.p90_s)}` : undefined} />
            <Stat label="MTTR" value={fmtSeconds(s?.mttr.median_s)} loading={!s} sampleSize={s?.mttr.n} hint={s?.mttr.p90_s != null ? `p90 ${fmtSeconds(s.mttr.p90_s)}` : undefined} />
            <Stat
              label="Root cause named"
              value={s?.root_cause_rate == null ? "—" : `${Math.round(s.root_cause_rate * 100)}%`}
              loading={!s}
              hint="of investigated incidents"
            />
            <Stat label="Recovery verified" value={judged ? `${verified}/${judged}` : "—"} loading={!s} hint="independent check after execution" />
          </div>
        </Panel>
      )}

      <div className="grid min-w-0 grid-cols-1 gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <Panel title="Open now" meta={open.data ? `${open.data.total} open` : undefined}>
          <DataTable
            columns={OPEN_COLUMNS}
            rows={open.data?.items.slice(0, 10)}
            rowKey={(i) => i.key}
            loading={open.isLoading}
            error={open.error}
            onRetry={() => void open.refetch()}
            onRowClick={(i) => void navigate(`/incidents/${i.key}`)}
            caption="Open incidents"
            empty={{ title: "Nothing open", description: "Incidents open when Prometheus alerts fire or the Sentinel detects an anomaly." }}
          />
        </Panel>
        <Panel title={`Incidents per day`} meta={s ? `${s.detected} detected · ${s.resolved} resolved · ${s.escalated} escalated` : undefined}>
          {!chart ? <Skeleton className="h-[180px]" /> : s && s.detected === 0 ? (
            <EmptyState title="No incidents in this window" description="Choose a longer window or run the demo fault." />
          ) : (
            <EChart option={chart} height={180} ariaLabel={`Incidents detected and resolved per day over ${days} days`} />
          )}
        </Panel>
      </div>

      <div className="grid min-w-0 grid-cols-1 gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <Panel title="Agent squad" meta={s ? `${fmtNumber(s.tokens)} tokens · $${s.cost_usd.toFixed(4)}` : undefined}>
          <DataTable
            columns={AGENT_COLUMNS}
            rows={s?.agents}
            rowKey={(r) => r.agent}
            loading={!s && !a.error}
            caption="Agent runs in the window"
            empty={{ title: "No agent runs in this window", description: "Agents run when an incident is investigated." }}
          />
        </Panel>
        <Panel title="Diagnosis and remediation">
          {!s ? <Skeleton className="h-32" /> : (
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-xs">
              <dt className="label-micro">Root causes</dt>
              <dd className="flex flex-wrap gap-1">
                {Object.keys(s.by_fault_class).length ? Object.entries(s.by_fault_class).map(([k, v]) => <Badge key={k} tone="signal">{humanise(k)} ×{v}</Badge>) : <span className="text-ink-3">none named</span>}
              </dd>
              <dt className="label-micro">Tribunal</dt>
              <dd className="flex flex-wrap gap-3">
                {Object.keys(s.hypotheses).length ? Object.entries(s.hypotheses).map(([k, v]) => (
                  <span key={k} className="flex items-center gap-1"><StatusGlyph status={verdictGlyph(k)} label={k} />{k} {v}</span>
                )) : <span className="text-ink-3">no hypotheses</span>}
              </dd>
              <dt className="label-micro">Actions</dt>
              <dd className="flex flex-wrap gap-3">
                {Object.keys(s.actions_by_status).length ? Object.entries(s.actions_by_status).map(([k, v]) => <span key={k}>{humanise(k)} {v}</span>) : <span className="text-ink-3">none proposed</span>}
              </dd>
              <dt className="label-micro">Detection</dt>
              <dd>
                {s.time_to_detect.n ? `median ${fmtSeconds(s.time_to_detect.median_s)} from fault start (n=${s.time_to_detect.n})` : <span className="text-ink-3">fault start is known only for Proving Ground scenarios</span>}
              </dd>
              <dt className="label-micro">Data</dt>
              <dd className="flex flex-wrap gap-1">
                {Object.entries(s.by_mode).map(([k, v]) => <Badge key={k} tone={k === "live" ? "neutral" : "copper"} mono>{k.toUpperCase()} ×{v}</Badge>)}
              </dd>
            </dl>
          )}
        </Panel>
      </div>
      <SloPanel />
      <ChangeLog />
    </Page>
  );
}
