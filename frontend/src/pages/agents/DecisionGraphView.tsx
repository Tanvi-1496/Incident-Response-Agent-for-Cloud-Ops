import { useMemo } from "react";
import {
  Background, BackgroundVariant, Controls, Handle, MarkerType, Position, ReactFlow,
  type Edge, type Node, type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/base.css";
import type { DecisionGraph, GraphNode } from "@/lib/api/types";
import { StatusGlyph } from "@/components/ui/StatusGlyph";
import { verdictGlyph } from "@/lib/format";
import { cn } from "@/lib/cn";
import { layoutGraph, neighbourhood, RELATION_LABEL } from "./layout";

const EDGE_COLOUR: Record<string, string> = {
  supports: "var(--color-healthy)",
  contradicts: "var(--color-critical)",
  addresses: "var(--color-signal)",
  cites: "var(--color-copper)",
};

type Data = { g: GraphNode; dim: boolean; selected: boolean };

function state(n: GraphNode): string | undefined {
  return (n.status ?? n.outcome ?? n.verdict) as string | undefined;
}

function GraphCard({ data }: NodeProps<Node<Data>>) {
  const { g, dim, selected } = data;
  const st = state(g);
  return (
    <div
      className={cn(
        "w-[240px] rounded-xs border bg-surface-1 px-2 py-1.5 text-left transition-opacity",
        g.type === "hypothesis" && g.root_cause ? "border-signal" : "border-line",
        selected && "outline outline-2 outline-signal",
        dim && "opacity-25",
      )}
    >
      <Handle type="target" position={Position.Left} className="!h-1.5 !w-1.5 !border-0 !bg-line" />
      <div className="flex items-center gap-1.5">
        <span className="label-micro">{g.type}</span>
        {g.type === "evidence" && <span className="font-mono text-micro text-ink-3">{g.id}</span>}
        {g.type === "action" && <span className="font-mono text-micro text-ink-3">{g.id}</span>}
        {st && <span className="ml-auto flex items-center gap-1 text-micro text-ink-3"><StatusGlyph status={verdictGlyph(st)} label={st} />{st}</span>}
      </div>
      <div className="line-clamp-2 text-xs text-ink">{g.label}</div>
      {g.type === "hypothesis" && typeof g.confidence === "number" && (
        <div className="font-mono text-micro text-ink-3">{Math.round(g.confidence * 100)}%{g.root_cause ? " · root cause" : ""}</div>
      )}
      {g.type === "action" && typeof g.rci === "number" && <div className="font-mono text-micro text-ink-3">RCI {g.rci} · {String(g.tier ?? "")}</div>}
      <Handle type="source" position={Position.Right} className="!h-1.5 !w-1.5 !border-0 !bg-line" />
    </div>
  );
}

const nodeTypes = { card: GraphCard };

/** The Agent Decision Graph: every edge is a stored record (tool call, citation, test), not model prose. */
export function DecisionGraphView({ graph, selected, onSelect, height = 620 }: {
  graph: DecisionGraph;
  selected: string | null;
  onSelect: (id: string | null) => void;
  height?: number;
}) {
  const near = useMemo(() => neighbourhood(graph, selected), [graph, selected]);
  // Large graphs open on the root cause and its neighbours (readable), not on all of it (tiny); zoom out for the rest.
  const focus = useMemo(() => {
    if (graph.nodes.length <= 25) return undefined;
    const root = graph.nodes.find((n) => n.type === "hypothesis" && n.root_cause) ?? graph.nodes.find((n) => n.type === "hypothesis");
    return root ? [...(neighbourhood(graph, root.id) ?? [])].map((id) => ({ id })) : undefined;
  }, [graph]);
  const nodes = useMemo<Node<Data>[]>(
    () =>
      layoutGraph(graph).map(({ node, x, y }) => ({
        id: node.id,
        type: "card",
        position: { x, y },
        data: { g: node, dim: !!near && !near.has(node.id), selected: node.id === selected },
        draggable: false,
        connectable: false,
        ariaLabel: `${node.type} ${node.label}`,
      })),
    [graph, near, selected],
  );
  const edges = useMemo<Edge[]>(
    () =>
      graph.edges.map((e) => {
        const on = !near || (near.has(e.source) && near.has(e.target) && (e.source === selected || e.target === selected));
        const colour = EDGE_COLOUR[e.relation] ?? "var(--color-ink-3)";
        return {
          id: `${e.source}>${e.target}:${e.relation}`,
          source: e.source,
          target: e.target,
          label: on && near ? RELATION_LABEL[e.relation] ?? e.relation : undefined,
          labelStyle: { fill: colour, fontSize: 10, fontFamily: "var(--font-mono)" },
          labelBgStyle: { fill: "var(--color-surface-1)" },
          style: { stroke: colour, strokeWidth: on && near ? 1.6 : 1, opacity: on ? 0.9 : 0.12, strokeDasharray: e.relation === "contradicts" ? "4 3" : undefined },
          markerEnd: { type: MarkerType.ArrowClosed, color: colour, width: 12, height: 12 },
        };
      }),
    [graph, near, selected],
  );

  return (
    <div style={{ height }} className="min-w-0 rounded-xs border border-line bg-canvas" data-testid="decision-graph">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={focus ? { nodes: focus, padding: 0.15 } : { padding: 0.1 }}
        minZoom={0.2}
        proOptions={{ hideAttribution: true }}
        nodesConnectable={false}
        elementsSelectable
        onNodeClick={(_, n) => onSelect(n.id === selected ? null : n.id)}
        onPaneClick={() => onSelect(null)}
      >
        <Background variant={BackgroundVariant.Dots} gap={16} size={1} color="var(--color-line)" />
        <Controls showInteractive={false} position="bottom-right" />
      </ReactFlow>
    </div>
  );
}
