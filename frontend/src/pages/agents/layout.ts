import type { DecisionGraph, GraphNode } from "@/lib/api/types";

/** Reading order, left to right: who looked → what they found → what it means → how it was checked / acted on. */
export const COLUMN: Record<GraphNode["type"], number> = { agent: 0, evidence: 1, hypothesis: 2, test: 3, action: 3 };
export const COL_X = 300;
export const ROW_Y = 72;

export interface Placed {
  node: GraphNode;
  x: number;
  y: number;
}

/**
 * Deterministic column layout: the same graph always draws the same way, so two people looking at an
 * incident see the same picture. Columns are centred on the tallest one; within a column, nodes keep
 * the server's order, except that actions sit under the tests sharing their column.
 */
export function layoutGraph(g: DecisionGraph): Placed[] {
  const cols = new Map<number, GraphNode[]>();
  const ordered = [...g.nodes].sort((a, b) => Number(a.type === "action") - Number(b.type === "action"));
  for (const n of ordered) {
    const c = COLUMN[n.type] ?? 1;
    if (!cols.has(c)) cols.set(c, []);
    cols.get(c)!.push(n);
  }
  const tallest = Math.max(0, ...[...cols.values()].map((c) => c.length));
  const out: Placed[] = [];
  for (const [c, nodes] of cols) {
    const offset = ((tallest - nodes.length) * ROW_Y) / 2;
    nodes.forEach((node, i) => out.push({ node, x: c * COL_X, y: offset + i * ROW_Y }));
  }
  return out;
}

/** The node and everything one edge away from it. */
export function neighbourhood(g: DecisionGraph, id: string | null): Set<string> | null {
  if (!id) return null;
  const s = new Set([id]);
  for (const e of g.edges) {
    if (e.source === id) s.add(e.target);
    if (e.target === id) s.add(e.source);
  }
  return s;
}

export const RELATION_LABEL: Record<string, string> = {
  collected: "collected",
  derived: "derived",
  proposed: "proposed",
  supports: "supports",
  contradicts: "contradicts",
  tested_by: "tested by",
  observed: "observed in",
  addresses: "addresses",
  cites: "cites",
};
