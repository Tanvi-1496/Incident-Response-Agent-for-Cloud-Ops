import { useMemo, useState } from "react";
import { Link } from "react-router";
import {
  Background, BackgroundVariant, Controls, Handle, MarkerType, Position, ReactFlow,
  type Edge, type Node, type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/base.css";
import { Page } from "@/layout/Page";
import { Panel } from "@/components/ui/Panel";
import { Button } from "@/components/ui/Button";
import { SeverityBadge, type Severity } from "@/components/ui/Badge";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { ApiError } from "@/lib/api/client";
import { useTopology, useTopologyRefresh } from "@/lib/api/hooks";
import type { Topology, TopologyIncident } from "@/lib/api/types";
import { fmtDateTime, fmtNumber } from "@/lib/format";
import { hasRole, useAuth } from "@/stores/auth";
import { toast } from "@/stores/toast";
import { cn } from "@/lib/cn";

/** Layers by longest call path from an entry point (a service nobody calls), so callers sit left of callees. */
export function layerServices(t: Pick<Topology, "services" | "edges">): Map<string, number> {
  const names = t.services.map((s) => s.service);
  const level = new Map(names.map((n) => [n, 0]));
  for (let i = 0; i < names.length; i++) {
    let changed = false;
    for (const e of t.edges) {
      const next = (level.get(e.caller) ?? 0) + 1;
      if (next > (level.get(e.callee) ?? 0) && next < names.length) {
        level.set(e.callee, next);
        changed = true;
      }
    }
    if (!changed) break; // cycles stop growing at the service count
  }
  return level;
}

/** Every service that calls ``service``, directly or not: the blast radius of a fault there. */
export function dependantsOf(t: Pick<Topology, "edges">, service: string): Set<string> {
  const out = new Set<string>();
  const stack = [service];
  while (stack.length) {
    const s = stack.pop()!;
    for (const e of t.edges) if (e.callee === s && e.caller !== service && !out.has(e.caller)) {
      out.add(e.caller);
      stack.push(e.caller);
    }
  }
  return out;
}

type Data = { name: string; incidents: TopologyIncident[]; inRadius: boolean; selected: boolean };
const SEV_ORDER = ["sev1", "sev2", "sev3", "sev4"];

function ServiceNode({ data }: NodeProps<Node<Data>>) {
  const worst = [...data.incidents].sort((a, b) => SEV_ORDER.indexOf(a.severity) - SEV_ORDER.indexOf(b.severity))[0];
  return (
    <div
      className={cn(
        "w-[190px] rounded-xs border bg-surface-1 px-2 py-1.5",
        worst ? "border-critical" : data.inRadius ? "border-warning border-dashed" : "border-line",
        data.selected && "outline outline-2 outline-signal",
      )}
    >
      <Handle type="target" position={Position.Left} className="!h-1.5 !w-1.5 !border-0 !bg-line" />
      <div className="flex items-center gap-2">
        <span className="font-mono text-sm text-ink">{data.name}</span>
        {worst && <SeverityBadge severity={worst.severity as Severity} className="ml-auto" />}
      </div>
      <div className="text-micro text-ink-3">
        {data.incidents.length ? `${data.incidents.length} open incident${data.incidents.length > 1 ? "s" : ""}` : data.inRadius ? "in blast radius" : "no open incident"}
      </div>
      <Handle type="source" position={Position.Right} className="!h-1.5 !w-1.5 !border-0 !bg-line" />
    </div>
  );
}
const nodeTypes = { service: ServiceNode };

export function TopologyPage() {
  const q = useTopology();
  const refresh = useTopologyRefresh();
  const user = useAuth((s) => s.user);
  const [selected, setSelected] = useState<string | null>(null);
  const t = q.data;

  // Blast radius of every service with an open incident (or of the selected one).
  const radius = useMemo(() => {
    if (!t) return new Set<string>();
    const sources = selected ? [selected] : t.services.filter((s) => s.open_incidents.length).map((s) => s.service);
    return new Set(sources.flatMap((s) => [...dependantsOf(t, s)]));
  }, [t, selected]);

  const { nodes, edges } = useMemo(() => {
    if (!t) return { nodes: [] as Node<Data>[], edges: [] as Edge[] };
    const level = layerServices(t);
    const rows = new Map<number, number>();
    const max = Math.max(1, ...t.edges.map((e) => e.calls));
    return {
      nodes: t.services.map<Node<Data>>((s) => {
        const l = level.get(s.service) ?? 0;
        const r = rows.get(l) ?? 0;
        rows.set(l, r + 1);
        return {
          id: s.service, type: "service", position: { x: l * 280, y: r * 96 }, draggable: false, connectable: false,
          data: { name: s.service, incidents: s.open_incidents, inRadius: radius.has(s.service), selected: s.service === selected },
          ariaLabel: `service ${s.service}`,
        };
      }),
      edges: t.edges.map<Edge>((e) => ({
        id: `${e.caller}>${e.callee}`, source: e.caller, target: e.callee,
        label: fmtNumber(e.calls), labelStyle: { fill: "var(--color-ink-3)", fontSize: 10, fontFamily: "var(--font-mono)" },
        labelBgStyle: { fill: "var(--color-canvas)" },
        style: { stroke: "var(--color-ink-3)", strokeWidth: 1 + 2 * (e.calls / max) },
        markerEnd: { type: MarkerType.ArrowClosed, color: "var(--color-ink-3)", width: 12, height: 12 },
      })),
    };
  }, [t, radius, selected]);

  const sel = t?.services.find((s) => s.service === selected);
  const notYet = q.error instanceof ApiError && q.error.status === 404;

  return (
    <Page
      title="Topology"
      lede="Who calls whom, derived from traces. Arrows point from caller to callee; a fault spreads against the arrows, to the callers — the blast radius."
      actions={hasRole(user, "responder") && (
        <Button size="sm" loading={refresh.isPending} onClick={() => refresh.mutate(undefined, {
          onSuccess: (r) => toast({ tone: "info", title: "Topology rebuilt", description: `${r.edges.length} call paths from traces` }),
          onError: (e) => toast({ tone: "critical", title: "Refresh failed", description: (e as Error).message }),
        })}>Rebuild from traces</Button>
      )}
    >
      <div className="grid min-w-0 grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
        <Panel title="Service graph" meta={t ? `${t.services.length} services · snapshot ${fmtDateTime(t.captured_at)} · ${t.source}` : undefined}>
          {notYet ? (
            <EmptyState title="No topology yet" description="It is built from Jaeger traces every few minutes; responders can rebuild it now." />
          ) : q.error ? <ErrorState error={q.error} onRetry={() => void q.refetch()} /> : !t ? <Skeleton className="h-[520px]" /> : (
            <div style={{ height: 520 }} className="rounded-xs border border-line bg-canvas" data-testid="topology-graph">
              <ReactFlow
                nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView minZoom={0.3}
                proOptions={{ hideAttribution: true }} nodesConnectable={false}
                onNodeClick={(_, n) => setSelected(n.id === selected ? null : n.id)} onPaneClick={() => setSelected(null)}
              >
                <Background variant={BackgroundVariant.Dots} gap={16} size={1} color="var(--color-line)" />
                <Controls showInteractive={false} position="bottom-right" />
              </ReactFlow>
            </div>
          )}
        </Panel>
        <Panel title={sel ? sel.service : "Blast radius"}>
          {!t ? <Skeleton className="h-24" /> : sel ? (
            <div className="flex flex-col gap-2 text-xs">
              <p className="text-ink-2">Calls: {t.edges.filter((e) => e.caller === sel.service).map((e) => e.callee).join(", ") || "nothing"}</p>
              <p className="text-ink-2">Called by: {t.edges.filter((e) => e.callee === sel.service).map((e) => e.caller).join(", ") || "nobody (entry point)"}</p>
              <p className="text-ink-2">If it fails, symptoms can appear in: {[...radius].sort().join(", ") || "no other service"}</p>
              <h3 className="label-micro mt-2">Open incidents</h3>
              {sel.open_incidents.length ? sel.open_incidents.map((i) => (
                <Link key={i.key} to={`/incidents/${i.key}`} className="flex items-center gap-2 hover:text-signal">
                  <SeverityBadge severity={i.severity as Severity} /><span className="font-mono">{i.key}</span><span className="line-clamp-1 text-ink-2">{i.title}</span>
                </Link>
              )) : <p className="text-ink-3">none</p>}
            </div>
          ) : (
            <p className="text-xs text-ink-2">
              {radius.size
                ? <>Services that call one with an open incident, and may show its symptoms: <span className="font-mono text-ink">{[...radius].sort().join(", ")}</span>. Select a service for its own blast radius.</>
                : "No open incidents. Select a service to see who depends on it."}
            </p>
          )}
        </Panel>
      </div>
    </Page>
  );
}
