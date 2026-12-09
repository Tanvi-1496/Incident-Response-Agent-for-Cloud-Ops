import { useMemo, useState, type FormEvent } from "react";
import { Page } from "@/layout/Page";
import { Panel } from "@/components/ui/Panel";
import { Button } from "@/components/ui/Button";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { EChart } from "@/components/charts/EChart";
import { token } from "@/components/charts/echarts";
import { useTelemetryCatalogue, useTelemetryQuery, useTelemetryServices, type TelemetryParams } from "@/lib/api/hooks";
import type { TelemetryResult } from "@/lib/api/types";
import { fmtDateTime } from "@/lib/format";
import { Field, RangePicker, ServicePicker, SourceBadge, selectCls } from "./shared";

function Lines({ data }: { data: TelemetryResult }) {
  const lines = [...(data.result.lines ?? [])].reverse();
  if (lines.length === 0) return <EmptyState title="No matching lines" description={data.result.note ?? "Nothing matched in this range."} />;
  return (
    <ol className="max-h-[60vh] overflow-auto font-mono text-xs" aria-label="Log lines, newest first">
      {lines.map((l, i) => (
        <li key={`${l.ts}-${i}`} className="flex gap-3 border-b border-line/50 py-1">
          <time className="shrink-0 whitespace-nowrap text-ink-3">{fmtDateTime(new Date(l.ts * 1000).toISOString())}</time>
          {/* Untrusted, already redacted by the API; rendered as text, never as HTML. */}
          <span className="min-w-0 break-all whitespace-pre-wrap text-ink-2">{l.line}</span>
        </li>
      ))}
    </ol>
  );
}

function Traces({ data }: { data: TelemetryResult }) {
  const traces = data.result.traces ?? [];
  if (traces.length === 0) return <EmptyState title="No traces" description={data.result.note ?? "No traces matched in this range."} />;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <thead className="text-left text-ink-3">
          <tr>
            <th className="py-1 pr-3 font-normal">Trace</th>
            <th className="py-1 pr-3 font-normal">Root operation</th>
            <th className="py-1 pr-3 text-right font-normal">Duration</th>
            <th className="py-1 pr-3 font-normal">Services</th>
            <th className="py-1 text-right font-normal">Error spans</th>
          </tr>
        </thead>
        <tbody>
          {traces.map((t) => (
            <tr key={t.trace_id} className="border-t border-line/50">
              <td className="py-1 pr-3 font-mono">{t.trace_id.slice(0, 16)}</td>
              <td className="py-1 pr-3">{t.root ?? "—"}</td>
              <td className="py-1 pr-3 text-right font-mono">{t.duration_ms} ms</td>
              <td className="py-1 pr-3">{t.services.join(", ")}</td>
              <td className="py-1 text-right font-mono">{t.error_spans.length}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Volume({ data }: { data: TelemetryResult }) {
  const ink3 = token("--color-ink-3", "#8c8878");
  const line = token("--color-line", "#3a3d33");
  const option = useMemo(() => {
    const palette = [token("--color-signal", "#c8f25a"), token("--color-critical", "#f2683f"), token("--color-copper", "#d08a5c")];
    return {
      animation: false,
      legend: { textStyle: { color: ink3, fontSize: 10 }, top: 0 },
      grid: { left: 44, right: 12, top: 24, bottom: 20 },
      tooltip: { trigger: "axis" },
      xAxis: { type: "time", axisLabel: { color: ink3, fontSize: 10 }, axisLine: { lineStyle: { color: line } } },
      yAxis: { type: "value", axisLabel: { color: ink3, fontSize: 10 }, splitLine: { lineStyle: { color: line, opacity: 0.4 } } },
      series: (data.result.series ?? []).map((s, j) => ({
        type: "line",
        name: s.labels.level ?? (Object.values(s.labels).join(" ") || "lines"),
        showSymbol: false,
        color: palette[j % palette.length],
        data: s.points.map(([t, v]) => [t * 1000, v]),
      })),
    };
  }, [data, ink3, line]);
  if (!data.result.series?.length) return <EmptyState title="No log volume" description="No lines in this range." />;
  return <EChart option={option} height={220} ariaLabel="Log lines per second by level" />;
}

/** Logs and traces through the allowlisted catalogue. Every line is untrusted: redacted by the API, shown as text. */
export function LogsPage() {
  const cat = useTelemetryCatalogue();
  const services = useTelemetryServices();
  const [picked, setService] = useState("");
  const service = picked || services.data?.[0] || "";
  const [minutes, setMinutes] = useState(60);
  const [template, setTemplate] = useState("error_logs");
  const [draft, setDraft] = useState("");
  const [text, setText] = useState("");
  const options = (cat.data ?? []).filter((t) => t.kind === "log" || t.kind === "trace");
  const current = options.find((t) => t.name === template);
  const needsText = current?.params.includes("text") ?? false;
  const params: TelemetryParams | null = service && current && (!needsText || text) ? { template, service, minutes, text: needsText ? text : undefined } : null;
  const q = useTelemetryQuery(params);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setText(draft.trim());
  };

  return (
    <Page
      title="Logs & traces"
      lede="Allowlisted Loki and Jaeger queries. Log text is untrusted: secrets are redacted before it leaves the API and it is never rendered as HTML."
      actions={
        <div className="flex flex-wrap items-center gap-3">
          {services.data && services.data.length > 0 && <ServicePicker services={services.data} value={service} onChange={setService} />}
          <Field label="Query">
            <select className={selectCls} value={template} onChange={(e) => setTemplate(e.target.value)} aria-label="Query">
              {options.map((t) => (
                <option key={t.name} value={t.name}>
                  {t.name.replaceAll("_", " ")}
                </option>
              ))}
            </select>
          </Field>
          <RangePicker value={minutes} onChange={setMinutes} />
        </div>
      }
    >
      {needsText && (
        <form onSubmit={submit} className="flex flex-wrap items-center gap-2">
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            maxLength={200}
            placeholder="Text to find (literal, not a regex)"
            aria-label="Text to find"
            className="h-8 min-w-0 flex-1 rounded-xs border border-line bg-surface-2 px-2 text-sm text-ink sm:max-w-md"
          />
          <Button type="submit" size="sm" disabled={!draft.trim()}>
            Search
          </Button>
        </form>
      )}
      <Panel
        title={current?.description ?? "Query"}
        actions={q.data ? <SourceBadge backend={q.data.backend} source={q.data.source} /> : undefined}
      >
        {services.isError ? (
          <ErrorState title="Telemetry backend unavailable" error={services.error} onRetry={() => services.refetch()} />
        ) : needsText && !text ? (
          <EmptyState title="Enter text to search for" description="The text is matched literally inside the service's logs." />
        ) : q.isLoading || !params ? (
          <Skeleton className="h-48" />
        ) : q.isError ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : q.data?.result.type === "traces" ? (
          <Traces data={q.data} />
        ) : q.data?.result.type === "series" ? (
          <Volume data={q.data} />
        ) : q.data ? (
          <Lines data={q.data} />
        ) : null}
      </Panel>
    </Page>
  );
}
