import { useState } from "react";
import { useNavigate } from "react-router";
import { Page } from "@/layout/Page";
import { Panel } from "@/components/ui/Panel";
import { DataTable, type Column } from "@/components/ui/DataTable";
import { SeverityBadge, Badge } from "@/components/ui/Badge";
import { StatusGlyph } from "@/components/ui/StatusGlyph";
import { Tabs, TabsList, Tab } from "@/components/ui/Primitives";
import { useIncidents } from "@/lib/api/hooks";
import type { Incident } from "@/lib/api/types";
import { STATUS_LABEL } from "@/lib/domain";
import { fmtDateTime, fmtDuration, humanise, statusGlyph } from "@/lib/format";

const COLUMNS: Column<Incident>[] = [
  { key: "key", header: "Incident", cell: (i) => <span className="font-mono text-ink">{i.key}</span> },
  { key: "sev", header: "Sev", cell: (i) => <SeverityBadge severity={i.severity} /> },
  {
    key: "status",
    header: "Status",
    cell: (i) => <StatusGlyph status={statusGlyph(i.status)} label={STATUS_LABEL[i.status] ?? i.status} showLabel />,
  },
  { key: "title", header: "Title", cell: (i) => <span className="line-clamp-1 text-ink-2">{i.title}</span>, className: "max-w-[520px]" },
  { key: "service", header: "Service", cell: (i) => <span className="font-mono text-xs">{i.service ?? "—"}</span> },
  { key: "fault", header: "Root cause", cell: (i) => (i.fault_class ? <Badge tone="signal">{humanise(i.fault_class)}</Badge> : <span className="text-ink-3">—</span>) },
  { key: "alerts", header: "Alerts", cell: (i) => i.alert_count, numeric: true },
  { key: "detected", header: "Detected", cell: (i) => <span className="font-mono text-xs">{fmtDateTime(i.detected_at)}</span> },
  { key: "age", header: "Open for", cell: (i) => fmtDuration(i.detected_at, i.resolved_at), numeric: true },
];

export function IncidentsPage() {
  const [state, setState] = useState<"open" | "closed" | "all">("open");
  const [q, setQ] = useState("");
  const navigate = useNavigate();
  const incidents = useIncidents({ state, q: q || undefined });
  return (
    <Page title="Live Incidents" lede="Every incident AEGIS has opened, newest first. Updates arrive over the live stream.">
      <Panel
        title="Incidents"
        meta={incidents.data ? `${incidents.data.total} total` : undefined}
        actions={
          <input
            aria-label="Search incidents"
            placeholder="Search key, title, summary"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            className="h-7 w-64 rounded-xs border border-line bg-surface-2 px-2 text-xs text-ink placeholder:text-ink-3"
          />
        }
        bodyClassName="p-0"
      >
        <Tabs value={state} onValueChange={(v) => setState(v as typeof state)}>
          <TabsList label="Incident state">
            <Tab value="open">Open</Tab>
            <Tab value="closed">Closed</Tab>
            <Tab value="all">All</Tab>
          </TabsList>
        </Tabs>
        <DataTable
          caption="Incidents"
          columns={COLUMNS}
          rows={incidents.data?.items}
          rowKey={(i) => i.key}
          loading={incidents.isLoading}
          error={incidents.error}
          onRetry={() => void incidents.refetch()}
          onRowClick={(i) => void navigate(`/incidents/${i.key}`)}
          empty={{
            title: state === "open" ? "No open incidents" : "No incidents",
            description: "Incidents open when Prometheus alerts or the Sentinel detect an anomaly.",
          }}
        />
      </Panel>
    </Page>
  );
}
