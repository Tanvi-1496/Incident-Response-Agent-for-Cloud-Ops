import { useMemo, useState } from "react";
import { Page } from "@/layout/Page";
import { Panel } from "@/components/ui/Panel";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { EChart } from "@/components/charts/EChart";
import { token } from "@/components/charts/echarts";
import { useTelemetryCatalogue, useTelemetryQuery, useTelemetryServices } from "@/lib/api/hooks";
import type { TelemetryTemplate } from "@/lib/api/types";
import { RangePicker, ServicePicker, SourceBadge, fmtUnit } from "./shared";

function MetricPanel({ t, service, minutes }: { t: TelemetryTemplate; service: string; minutes: number }) {
  const q = useTelemetryQuery({ template: t.name, service, minutes });
  const signal = token("--color-signal", "#c8f25a");
  const copper = token("--color-copper", "#d08a5c");
  const ink3 = token("--color-ink-3", "#8c8878");
  const line = token("--color-line", "#3a3d33");
  const series = useMemo(() => q.data?.result.series ?? [], [q.data]);
  const last = series[0]?.points.at(-1)?.[1];
  const option = useMemo(
    () => ({
      animation: false,
      grid: { left: 52, right: 12, top: 8, bottom: 20 },
      tooltip: { trigger: "axis", valueFormatter: (v: number) => fmtUnit(v, t.unit) },
      xAxis: { type: "time", axisLine: { lineStyle: { color: line } }, axisLabel: { color: ink3, fontSize: 10 } },
      yAxis: {
        type: "value",
        scale: true,
        splitLine: { lineStyle: { color: line, opacity: 0.4 } },
        axisLabel: { color: ink3, fontSize: 10, formatter: (v: number) => fmtUnit(v, t.unit) },
      },
      series: series.slice(0, 4).map((s, j) => ({
        type: "line",
        name: Object.values(s.labels).join(" ") || t.name,
        showSymbol: false,
        lineStyle: { width: 1.5 },
        color: j === 0 ? signal : copper,
        data: s.points.map(([ts, v]) => [ts * 1000, v]),
      })),
    }),
    [series, t.unit, t.name, signal, copper, ink3, line],
  );
  return (
    <Panel
      title={t.name.replaceAll("_", " ")}
      meta={q.data ? `now ${fmtUnit(last, t.unit)}` : undefined}
      actions={q.data ? <SourceBadge backend={q.data.backend} source={q.data.source} /> : undefined}
    >
      <p className="mb-2 text-xs text-ink-3">{t.description}</p>
      {q.isLoading ? (
        <Skeleton className="h-[140px]" />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : series.length === 0 ? (
        <EmptyState title="No data in this range" description={q.data?.result.note ?? "The query returned no series for this service."} />
      ) : (
        <EChart option={option} group="metrics" height={140} ariaLabel={`${t.name} for ${service}`} />
      )}
    </Panel>
  );
}

/** Every allowlisted metric for one service, side by side with a shared crosshair. Read-only. */
export function MetricsPage() {
  const cat = useTelemetryCatalogue();
  const services = useTelemetryServices();
  const [picked, setService] = useState("");
  const service = picked || services.data?.[0] || "";
  const [minutes, setMinutes] = useState(60);
  const metrics = (cat.data ?? []).filter((t) => t.kind === "metric");
  return (
    <Page
      title="Metrics"
      lede="The same allowlisted queries the agents use as evidence. No free-form PromQL: every chart is a catalogue template with validated parameters."
      actions={
        <div className="flex flex-wrap gap-3">
          {services.data && services.data.length > 0 && <ServicePicker services={services.data} value={service} onChange={setService} />}
          <RangePicker value={minutes} onChange={setMinutes} />
        </div>
      }
    >
      {services.isError ? (
        <ErrorState title="Telemetry backend unavailable" error={services.error} onRetry={() => services.refetch()} />
      ) : services.data && services.data.length === 0 ? (
        <EmptyState title="No services reporting" description="No service has reported metrics in the last 10 minutes." />
      ) : !service || cat.isLoading ? (
        <Skeleton className="h-60" />
      ) : (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
          {metrics.map((t) => (
            <MetricPanel key={t.name} t={t} service={service} minutes={minutes} />
          ))}
        </div>
      )}
    </Page>
  );
}
