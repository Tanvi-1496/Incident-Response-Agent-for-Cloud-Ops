import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router";
import { Page } from "@/layout/Page";
import { Panel } from "@/components/ui/Panel";
import { Badge, SeverityBadge } from "@/components/ui/Badge";
import { DataTable, type Column } from "@/components/ui/DataTable";
import { Stat } from "@/components/ui/Stat";
import { useIncidents, useRcaSummary } from "@/lib/api/hooks";
import type { Incident } from "@/lib/api/types";
import { fmtDateTime, fmtSeconds, humanise } from "@/lib/format";

const SEVERITIES = ["sev1", "sev2", "sev3", "sev4"] as const;

function ttr(i: Incident): number | null {
  return i.resolved_at ? (Date.parse(i.resolved_at) - Date.parse(i.detected_at)) / 1000 : null;
}

const COLUMNS: Column<Incident>[] = [
  { key: "key", header: "Incident", cell: (i) => <span className="font-mono whitespace-nowrap text-ink">{i.key}</span> },
  { key: "sev", header: "Sev", cell: (i) => <SeverityBadge severity={i.severity} /> },
  { key: "title", header: "Title", cell: (i) => <span className="line-clamp-1 text-ink-2">{i.title}</span>, className: "max-w-[480px]" },
  { key: "service", header: "Service", cell: (i) => <span className="font-mono text-xs">{i.service ?? "—"}</span> },
  {
    key: "cause",
    header: "Root cause",
    cell: (i) => (i.fault_class ? <Badge tone="signal">{humanise(i.fault_class)}</Badge> : <span className="text-xs text-ink-3">not named</span>),
  },
  { key: "detected", header: "Detected", cell: (i) => <span className="font-mono text-xs whitespace-nowrap">{fmtDateTime(i.detected_at)}</span> },
  { key: "ttr", header: "Time to resolve", cell: (i) => fmtSeconds(ttr(i)), numeric: true },
  {
    key: "report",
    header: "",
    cell: (i) => (
      <Link to={`/incidents/${i.key}/report`} onClick={(e) => e.stopPropagation()} className="text-xs text-signal underline">
        report
      </Link>
    ),
  },
];

/** Closed incidents: what happened, what caused it, how long it took. */
export function HistoryPage() {
  const [q, setQ] = useState("");
  const [severity, setSeverity] = useState<string>("");
  const [fault, setFault] = useState<string>("");
  const navigate = useNavigate();
  const incidents = useIncidents({
    state: "closed",
    q: q || undefined,
    severity: severity ? [severity] : undefined,
    fault_class: fault || undefined,
  });
  const faults = useRcaSummary();
  const rows = incidents.data?.items;
  const stats = useMemo(() => {
    const t = (rows ?? []).map(ttr).filter((x): x is number => x !== null).sort((a, b) => a - b);
    return { n: t.length, median: t.length ? t[Math.floor((t.length - 1) / 2)] : null, named: (rows ?? []).filter((i) => i.fault_class).length };
  }, [rows]);
  const select = "h-7 rounded-xs border border-line bg-surface-2 px-2 text-xs text-ink";

  return (
    <Page title="History" lede="Closed incidents, newest first: their root cause, how long they took, and the report written at the end.">
      <Panel>
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-3">
          <Stat label="Closed (filtered)" value={incidents.data?.total ?? "—"} loading={incidents.isLoading} />
          <Stat label="Median time to resolve" value={fmtSeconds(stats.median)} sampleSize={stats.n} loading={incidents.isLoading} hint="of the rows shown" />
          <Stat label="Root cause named" value={rows ? `${stats.named}/${rows.length}` : "—"} loading={incidents.isLoading} />
        </div>
      </Panel>
      <Panel
        title="Closed incidents"
        bodyClassName="p-0"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <input aria-label="Search history" placeholder="Search key, title, summary" value={q} onChange={(e) => setQ(e.target.value)}
              className="h-7 w-56 rounded-xs border border-line bg-surface-2 px-2 text-xs text-ink placeholder:text-ink-3" />
            <select aria-label="Severity" value={severity} onChange={(e) => setSeverity(e.target.value)} className={select}>
              <option value="">all severities</option>
              {SEVERITIES.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
            <select aria-label="Root cause" value={fault} onChange={(e) => setFault(e.target.value)} className={select}>
              <option value="">all root causes</option>
              {faults.data?.faults.filter((f) => f.named_root_cause > 0).map((f) => (
                <option key={f.fault_class} value={f.fault_class}>{humanise(f.fault_class)}</option>
              ))}
            </select>
          </div>
        }
      >
        <DataTable
          caption="Closed incidents"
          columns={COLUMNS}
          rows={rows}
          rowKey={(i) => i.key}
          loading={incidents.isLoading}
          error={incidents.error}
          onRetry={() => void incidents.refetch()}
          onRowClick={(i) => void navigate(`/incidents/${i.key}`)}
          empty={{ title: "No closed incidents match", description: "Clear the filters, or resolve an incident first." }}
        />
      </Panel>
    </Page>
  );
}
