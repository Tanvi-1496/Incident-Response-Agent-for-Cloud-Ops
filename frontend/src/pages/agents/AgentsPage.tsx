import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { Page } from "@/layout/Page";
import { Panel } from "@/components/ui/Panel";
import { EmptyState, ErrorState, Skeleton, SkeletonLines } from "@/components/ui/States";
import { StatusGlyph } from "@/components/ui/StatusGlyph";
import { useAgentRuns, useDecisionGraph, useIncidents } from "@/lib/api/hooks";
import type { DecisionGraph, GraphNode } from "@/lib/api/types";
import { fmtDuration, fmtNumber, verdictGlyph } from "@/lib/format";
import { DecisionGraphView } from "./DecisionGraphView";
import { RELATION_LABEL } from "./layout";

function NodeDetail({ graph, id, incident, onSelect }: { graph: DecisionGraph; id: string; incident: string; onSelect: (id: string) => void }) {
  const byId = useMemo(() => new Map(graph.nodes.map((n) => [n.id, n])), [graph]);
  const n = byId.get(id);
  if (!n) return null;
  const links = graph.edges.filter((e) => e.source === id || e.target === id);
  const st = (n.status ?? n.outcome ?? n.verdict) as string | undefined;
  return (
    <div className="flex flex-col gap-2 text-xs">
      <div className="flex items-center gap-2">
        <span className="label-micro">{n.type}</span>
        <span className="font-mono text-ink-3">{n.id}</span>
        {st && <span className="ml-auto flex items-center gap-1 text-ink-2"><StatusGlyph status={verdictGlyph(st)} label={st} />{st}</span>}
      </div>
      <p className="text-sm text-ink">{n.label}</p>
      {typeof n.summary === "string" && n.summary && <p className="text-ink-2">{n.summary}</p>}
      {n.type === "evidence" && (
        <Link to={`/incidents/${incident}?evidence=${encodeURIComponent(n.id)}`} className="text-signal underline">Open in the Evidence Ledger</Link>
      )}
      {n.type === "action" && <Link to={`/incidents/${incident}`} className="text-signal underline">Open the action in the workspace</Link>}
      <h3 className="label-micro mt-2">Connections ({links.length})</h3>
      <ul className="flex flex-col gap-1">
        {links.map((e) => {
          const other: GraphNode | undefined = byId.get(e.source === id ? e.target : e.source);
          const rel = RELATION_LABEL[e.relation] ?? e.relation;
          return (
            <li key={`${e.source}${e.target}${e.relation}`}>
              <button type="button" className="text-left hover:text-signal" onClick={() => other && onSelect(other.id)}>
                <span className="font-mono text-ink-3">{e.source === id ? `${rel} →` : `← ${rel}`}</span>{" "}
                <span className="text-ink">{other?.label ?? (e.source === id ? e.target : e.source)}</span>
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** Agents: the Decision Graph of one incident and the reasoning record (tools, LLM calls) behind it. */
export function AgentsPage() {
  const [params, setParams] = useSearchParams();
  const incidents = useIncidents({ state: "all" });
  const key = params.get("incident") ?? incidents.data?.items[0]?.key ?? "";
  const graph = useDecisionGraph(key);
  const runs = useAgentRuns(key);
  const [selected, setSelected] = useState<string | null>(null);
  const pick = (k: string) => {
    setSelected(null);
    setParams({ incident: k });
  };

  return (
    <Page
      title="Agents"
      lede="Who looked at what, what it supported or contradicted, and how it was tested — drawn from stored records, so every edge can be checked."
      actions={
        <label className="flex items-center gap-2 text-xs text-ink-2">
          Incident
          <select
            value={key}
            onChange={(e) => pick(e.target.value)}
            className="rounded-xs border border-line bg-surface-1 px-2 py-1 font-mono text-xs text-ink"
            disabled={!incidents.data?.items.length}
          >
            {incidents.data?.items.map((i) => (
              <option key={i.key} value={i.key}>{i.key} · {i.status}</option>
            ))}
          </select>
        </label>
      }
    >
      {incidents.error ? <ErrorState error={incidents.error} /> : !incidents.isLoading && !key ? (
        <EmptyState title="No incidents yet" description="The Decision Graph appears once an incident has been investigated." />
      ) : (
        <>
          <div className="grid min-w-0 grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_340px]">
            <Panel
              title="Decision graph"
              meta={graph.data ? `${graph.data.nodes.length} nodes · ${graph.data.edges.length} edges` : undefined}
              actions={<Link to={`/incidents/${key}`} className="text-xs text-signal underline">{key} workspace</Link>}
            >
              {graph.error ? <ErrorState error={graph.error} /> : !graph.data ? <Skeleton className="h-[620px]" /> : graph.data.nodes.length === 0 ? (
                <EmptyState title="Nothing recorded yet" description="Nodes appear as agents run." />
              ) : (
                <DecisionGraphView graph={graph.data} selected={selected} onSelect={setSelected} />
              )}
            </Panel>
            <Panel title="Selected">
              {selected && graph.data ? (
                <NodeDetail graph={graph.data} id={selected} incident={key} onSelect={setSelected} />
              ) : (
                <p className="text-xs text-ink-3">Select a node to see what it is and everything one step away from it.</p>
              )}
              <h3 className="label-micro mt-4">Edges</h3>
              <ul className="mt-1 grid grid-cols-2 gap-x-2 text-micro text-ink-3">
                <li><span className="text-healthy">━</span> supports</li>
                <li><span className="text-critical">┅</span> contradicts</li>
                <li><span className="text-signal">━</span> addresses</li>
                <li><span className="text-copper">━</span> cites</li>
                <li><span className="text-ink-3">━</span> collected / tested</li>
              </ul>
            </Panel>
          </div>

          <Panel title="Reasoning record" meta={runs.data ? `${runs.data.length} runs` : undefined}>
            {runs.error ? <ErrorState error={runs.error} /> : !runs.data ? <SkeletonLines lines={6} /> : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead className="label-micro text-left">
                    <tr><th className="py-1 pr-3">Agent</th><th className="pr-3">Status</th><th className="pr-3">Took</th><th className="pr-3">Tools</th><th className="pr-3">Reasoner</th><th className="pr-3 text-right">Tokens</th><th>Summary</th></tr>
                  </thead>
                  <tbody>
                    {runs.data.map((r) => (
                      <tr key={r.id} className="border-t border-line align-top">
                        <td className="py-1 pr-3 font-mono">{r.agent}</td>
                        <td className="pr-3">{r.status}{r.retries ? ` (${r.retries} retries)` : ""}</td>
                        <td className="pr-3 font-mono">{r.ended_at ? fmtDuration(r.started_at, r.ended_at) : "running"}</td>
                        <td className="pr-3 font-mono">{r.tool_calls.length}</td>
                        <td className="pr-3">
                          {r.llm_calls.length === 0 ? (
                            <span className="text-ink-3">deterministic{r.provider ? ` (${r.provider})` : ""}, no LLM call</span>
                          ) : (
                            r.llm_calls.map((c, i) => (
                              <div key={i} className="font-mono">
                                {c.provider}/{c.model} · {c.latency_ms} ms{c.fallback_from ? ` · fell back from ${c.fallback_from}` : ""}{!c.ok && <span className="text-critical"> · {c.error}</span>}
                              </div>
                            ))
                          )}
                        </td>
                        <td className="pr-3 text-right font-mono">{fmtNumber(r.tokens_in + r.tokens_out)}</td>
                        <td className="text-ink-2">{r.error ? <span className="text-critical">{r.error}</span> : r.output_summary}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>
        </>
      )}
    </Page>
  );
}
