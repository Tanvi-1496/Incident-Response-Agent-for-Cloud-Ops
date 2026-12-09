import { useState } from "react";
import { Link } from "react-router";
import { Page } from "@/layout/Page";
import { Panel } from "@/components/ui/Panel";
import { Badge } from "@/components/ui/Badge";
import { EmptyState, ErrorState, SkeletonLines } from "@/components/ui/States";
import { StatusGlyph } from "@/components/ui/StatusGlyph";
import { useRcaHypotheses, useRcaSummary } from "@/lib/api/hooks";
import { humanise, verdictGlyph } from "@/lib/format";

const STATUSES = ["survived", "refuted", "inconclusive", "proposed"] as const;

function Bar({ counts }: { counts: Record<string, number> }) {
  const total = Object.values(counts).reduce((a, b) => a + b, 0) || 1;
  const colour: Record<string, string> = { survived: "bg-healthy", refuted: "bg-critical", inconclusive: "bg-warning" };
  return (
    <div className="flex h-2 w-full min-w-24 overflow-hidden rounded-xs bg-surface-2" role="img"
      aria-label={Object.entries(counts).map(([k, v]) => `${k} ${v}`).join(", ")}>
      {Object.entries(counts).map(([k, v]) => <div key={k} className={colour[k] ?? "bg-ink-3"} style={{ width: `${(100 * v) / total}%` }} />)}
    </div>
  );
}

/** RCA Explorer: every hypothesis AEGIS has weighed, and how the Hypothesis Tribunal ruled on it. */
export function RcaExplorerPage() {
  const [status, setStatus] = useState("");
  const [fault, setFault] = useState("");
  const [rootOnly, setRootOnly] = useState(false);
  const summary = useRcaSummary();
  const rows = useRcaHypotheses({ status: status || undefined, fault_class: fault || undefined, root_cause_only: rootOnly || undefined });
  const s = summary.data;
  const select = "h-7 rounded-xs border border-line bg-surface-2 px-2 text-xs text-ink";

  return (
    <Page
      title="RCA Explorer"
      lede="Every hypothesis across incidents and the Tribunal's verdict on it. A hypothesis is kept only if it survives tests that could have refuted it."
    >
      <div className="grid min-w-0 grid-cols-1 gap-4 lg:grid-cols-2">
        <Panel title="By fault class" meta={s ? `${s.hypotheses} hypotheses · ${s.incidents} incidents` : undefined}>
          {summary.error ? <ErrorState error={summary.error} /> : !s ? <SkeletonLines lines={5} /> : !s.faults.length ? (
            <EmptyState title="No hypotheses yet" description="They appear once an incident is investigated." />
          ) : (
            <table className="w-full text-xs">
              <thead className="label-micro text-left"><tr><th className="py-1">Fault class</th><th>Verdicts</th><th className="text-right">Named root cause</th><th className="text-right">Confirmed by operator</th></tr></thead>
              <tbody>
                {s.faults.map((f) => (
                  <tr key={f.fault_class} className="border-t border-line">
                    <td className="py-1.5 pr-3">
                      <button type="button" className="text-left hover:text-signal" onClick={() => setFault(f.fault_class === fault ? "" : f.fault_class)}>
                        {humanise(f.fault_class)} <span className="font-mono text-ink-3">×{f.hypotheses}</span>
                      </button>
                    </td>
                    <td className="w-40 pr-3"><Bar counts={f.by_status} /></td>
                    <td className="text-right font-mono">{f.named_root_cause}</td>
                    <td className="text-right font-mono">{f.operator.confirm_root_cause ?? 0}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>
        <Panel title="By falsification test" meta="how often each test let a hypothesis survive">
          {!s ? <SkeletonLines lines={5} /> : !s.tests.length ? <EmptyState title="No tests run yet" description="The Tribunal runs tests during investigations." /> : (
            <table className="w-full text-xs">
              <thead className="label-micro text-left"><tr><th className="py-1">Test</th><th>Outcomes</th><th className="text-right">Runs</th></tr></thead>
              <tbody>
                {s.tests.map((t) => (
                  <tr key={t.template} className="border-t border-line">
                    <td className="py-1.5 pr-3 font-mono">{t.template}</td>
                    <td className="w-48 pr-3"><Bar counts={t.by_outcome} /></td>
                    <td className="text-right font-mono">{t.runs}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <p className="mt-2 flex gap-3 text-micro text-ink-3">
            <span><span className="text-healthy">■</span> survived</span><span><span className="text-critical">■</span> refuted</span><span><span className="text-warning">■</span> inconclusive</span>
          </p>
        </Panel>
      </div>

      <Panel
        title="Hypotheses"
        meta={rows.data ? `${rows.data.length} shown` : undefined}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <select aria-label="Verdict" value={status} onChange={(e) => setStatus(e.target.value)} className={select}>
              <option value="">all verdicts</option>
              {STATUSES.map((x) => <option key={x} value={x}>{x}</option>)}
            </select>
            <select aria-label="Fault class" value={fault} onChange={(e) => setFault(e.target.value)} className={select}>
              <option value="">all fault classes</option>
              {s?.faults.map((f) => <option key={f.fault_class} value={f.fault_class}>{humanise(f.fault_class)}</option>)}
            </select>
            <label className="flex items-center gap-1 text-xs text-ink-2">
              <input type="checkbox" checked={rootOnly} onChange={(e) => setRootOnly(e.target.checked)} /> root causes only
            </label>
          </div>
        }
      >
        {rows.error ? <ErrorState error={rows.error} /> : !rows.data ? <SkeletonLines lines={8} /> : !rows.data.length ? (
          <EmptyState title="No hypotheses match" description="Clear the filters." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="label-micro text-left">
                <tr><th className="py-1 pr-3">Incident</th><th className="pr-3">Hypothesis</th><th className="pr-3">Verdict</th><th className="pr-3 text-right">Prior → posterior</th><th>Tests</th></tr>
              </thead>
              <tbody>
                {rows.data.map((h) => (
                  <tr key={`${h.incident}-${h.label}`} className="border-t border-line align-top">
                    <td className="py-1.5 pr-3 whitespace-nowrap"><Link to={`/incidents/${h.incident}`} className="font-mono text-signal underline">{h.incident}</Link></td>
                    <td className="pr-3">
                      <span className="font-mono text-ink-3">{h.label}</span> <span className="text-ink">{h.title}</span>
                      {h.is_root_cause && <Badge tone="signal" className="ml-1">root cause</Badge>}
                      <div className="text-micro text-ink-3">{humanise(h.fault_class)} · {h.component} · {humanise(h.relation)}</div>
                    </td>
                    <td className="pr-3 whitespace-nowrap"><StatusGlyph status={verdictGlyph(h.status)} label={h.status} showLabel /></td>
                    <td className="pr-3 text-right font-mono whitespace-nowrap">{Math.round(h.prior * 100)}% → {Math.round(h.confidence * 100)}%</td>
                    <td>
                      <div className="flex flex-wrap gap-x-3 gap-y-0.5">
                        {h.tests.length ? h.tests.map((t, i) => (
                          <span key={i} className="flex items-center gap-1 whitespace-nowrap"><StatusGlyph status={verdictGlyph(t.outcome)} label={t.outcome} /><span className="font-mono">{t.template}</span></span>
                        )) : <span className="text-ink-3">none</span>}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </Page>
  );
}
