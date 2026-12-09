import { useMemo, useState } from "react";
import { Page } from "@/layout/Page";
import { Panel } from "@/components/ui/Panel";
import { Badge, SeverityBadge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { StatusGlyph, type Status } from "@/components/ui/StatusGlyph";
import { LifecycleTrack } from "@/components/ui/LifecycleTrack";
import { ModeBanner } from "@/components/ui/ModeBanner";
import { Stat } from "@/components/ui/Stat";
import { EmptyState, ErrorState, Kbd, SkeletonLines } from "@/components/ui/States";
import { Dialog, Tab, TabPanel, Tabs, TabsList } from "@/components/ui/Primitives";
import { AgentGlyph } from "@/components/icons/AgentGlyph";
import { EChart } from "@/components/charts/EChart";
import { baseOption } from "@/components/charts/echarts";
import { AGENTS } from "@/lib/domain";
import { toast } from "@/stores/toast";
import { LogoMark, Wordmark } from "@/components/brand/Logo";

const SWATCHES = [
  ["canvas", "#0E0F0C"], ["surface-1", "#161712"], ["surface-2", "#1E201A"], ["surface-3", "#272A22"],
  ["line", "#3A3D33"], ["line-strong", "#666A5B"], ["ink", "#EDE8DA"], ["ink-2", "#B8B3A2"], ["ink-3", "#8C8878"],
  ["signal", "#C8F25A"], ["copper", "#D08A5C"], ["healthy", "#6CC08C"], ["warning", "#E6AE45"],
  ["critical", "#F2683F"], ["info", "#93B8B2"], ["resolved", "#A7B29A"],
] as const;

/** Deterministic sample series for the gallery only (a sine wave with one spike), never used elsewhere. */
function sampleSeries(): [number, number][] {
  const start = Date.UTC(2026, 0, 1, 14, 0, 0);
  return Array.from({ length: 90 }, (_, i) => {
    const spike = i > 52 && i < 66 ? 0.16 * Math.sin(((i - 52) / 14) * Math.PI) : 0;
    return [start + i * 20_000, +(0.012 + 0.004 * Math.sin(i / 6) + spike).toFixed(4)];
  });
}

export function DesignGallery() {
  const [open, setOpen] = useState(false);
  const option = useMemo(() => {
    const base = baseOption();
    const data = sampleSeries();
    return {
      ...base,
      series: [
        {
          type: "line",
          name: "error ratio (sample)",
          showSymbol: false,
          data,
          lineStyle: { width: 1.5 },
          markArea: {
            itemStyle: { color: "rgba(200,242,90,0.10)" },
            data: [[{ xAxis: data[52]![0] }, { xAxis: data[66]![0] }]],
          },
          markLine: {
            symbol: "none",
            lineStyle: { color: "#D08A5C", type: "solid" },
            label: { formatter: "deploy (sample)", color: "#D08A5C" },
            data: [{ xAxis: data[50]![0] }],
          },
        },
      ],
    };
  }, []);

  return (
    <Page
      title="Design system"
      lede="Every AEGIS component in one place. Values on this page are samples for review and are labelled as such."
      actions={<Badge tone="copper" mono>SAMPLE VALUES</Badge>}
    >
      <div className="grid grid-cols-12 gap-4">
        <Panel title="Brand" className="col-span-12 md:col-span-4">
          <div className="flex items-center gap-6">
            <LogoMark size={56} animate />
            <div className="flex flex-col gap-2">
              <Wordmark />
              <p className="font-serif text-display-sm italic">Proof, not prose.</p>
            </div>
          </div>
        </Panel>
        <Panel title="Colour tokens" className="col-span-12 md:col-span-8">
          <div className="grid grid-cols-4 gap-2 sm:grid-cols-8">
            {SWATCHES.map(([name, hex]) => (
              <div key={name} className="flex flex-col gap-1">
                <span className="h-10 rounded-xs border border-line" style={{ background: `var(--color-${name})` }} />
                <span className="font-mono text-micro text-ink-2">{name}</span>
                <span className="font-mono text-micro text-ink-3">{hex}</span>
              </div>
            ))}
          </div>
        </Panel>

        <Panel title="Typography" className="col-span-12 md:col-span-6">
          <div className="flex flex-col gap-2">
            <p className="font-serif text-display-md">orders: elevated 5xx rate</p>
            <p className="text-lg">Panel title — IBM Plex Sans 16</p>
            <p className="text-sm text-ink-2">Default UI text — IBM Plex Sans 13 / 20.</p>
            <p className="font-mono text-sm tabular-nums">INC-0007 · EV-031 · sha256 9f2c41ab07e1 · 0.81</p>
            <span className="label-micro">Section label — mono micro</span>
          </div>
        </Panel>

        <Panel title="Status and severity" className="col-span-12 md:col-span-6">
          <div className="flex flex-col gap-3">
            <div className="flex flex-wrap gap-4">
              {(["healthy", "warning", "critical", "info", "running", "resolved", "change", "unknown"] as Status[]).map((s) => (
                <StatusGlyph key={s} status={s} showLabel />
              ))}
            </div>
            <div className="flex flex-wrap gap-2">
              <SeverityBadge severity="sev1" />
              <SeverityBadge severity="sev2" />
              <SeverityBadge severity="sev3" />
              <SeverityBadge severity="sev4" />
              <Badge tone="signal">agent running</Badge>
              <Badge tone="copper" mono>v1.8.2</Badge>
            </div>
            <div className="flex flex-wrap gap-2">
              <ModeBanner mode="demo" />
              <ModeBanner mode="replay" />
              <ModeBanner mode="offline" />
            </div>
            <LifecycleTrack status="investigating" />
            <LifecycleTrack status="escalated" />
          </div>
        </Panel>

        <Panel title="Agents" className="col-span-12 md:col-span-6">
          <ul className="grid grid-cols-2 gap-2">
            {AGENTS.map((a) => (
              <li key={a.id} className="flex items-start gap-2 rounded-xs border border-line p-2">
                <AgentGlyph agent={a.id} className="mt-0.5 text-signal" />
                <div>
                  <div className="text-sm">{a.name}</div>
                  <div className="text-xs text-ink-3">{a.role}</div>
                </div>
              </li>
            ))}
          </ul>
        </Panel>

        <Panel title="Buttons, dialogs, toasts" className="col-span-12 md:col-span-6">
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="primary" onClick={() => setOpen(true)}>Open dialog</Button>
            <Button onClick={() => toast({ title: "Sample notification", description: "Toasts announce background events.", tone: "signal" })}>
              Show toast
            </Button>
            <Button variant="ghost" onClick={() => toast({ title: "Sample failure", description: "Errors stay until dismissed.", tone: "critical" })}>
              Show error toast
            </Button>
            <Button variant="danger" disabled title="Danger buttons need a confirmation step">Danger (disabled)</Button>
            <Button loading>Loading</Button>
            <span className="flex items-center gap-1 text-xs text-ink-3"><Kbd>Ctrl</Kbd><Kbd>K</Kbd> palette</span>
          </div>
          <Dialog
            open={open}
            onOpenChange={setOpen}
            title="Sample dialog"
            description="Focus is trapped; Esc closes."
            footer={<Button variant="primary" onClick={() => setOpen(false)}>Close</Button>}
          >
            <p className="text-sm text-ink-2">Destructive dialogs additionally require typing the target name.</p>
          </Dialog>
        </Panel>

        <Panel title="Stats (sample)" className="col-span-12 md:col-span-6">
          <div className="grid grid-cols-3 gap-4">
            <Stat label="MTTR" value="18:42" unit="mm:ss" sampleSize={12} hint="sample" />
            <Stat label="MTTA" value="02:10" unit="mm:ss" sampleSize={12} hint="sample" />
            <Stat label="Loading" value="" loading />
          </div>
        </Panel>

        <Panel title="States" className="col-span-12 md:col-span-6">
          <Tabs defaultValue="empty">
            <TabsList label="State examples">
              <Tab value="empty">Empty</Tab>
              <Tab value="error">Error</Tab>
              <Tab value="loading">Loading</Tab>
            </TabsList>
            <TabPanel value="empty" className="pt-2">
              <EmptyState title="No incidents yet" description="Incidents appear here when Alertmanager or Sentinel reports a problem." />
            </TabPanel>
            <TabPanel value="error" className="pt-2">
              <ErrorState error={Object.assign(new Error("The AEGIS API is unreachable."), { correlationId: "sample-3f9a" })} onRetry={() => undefined} />
            </TabPanel>
            <TabPanel value="loading" className="pt-2">
              <SkeletonLines lines={4} />
            </TabPanel>
          </Tabs>
        </Panel>

        <Panel title="Seismograph chart (sample series)" className="col-span-12">
          <EChart option={option} height={180} ariaLabel="Sample error ratio over 30 minutes with a spike after a deployment" />
        </Panel>
      </div>
    </Page>
  );
}
