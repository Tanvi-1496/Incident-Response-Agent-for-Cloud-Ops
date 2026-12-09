import { useState } from "react";
import { Page } from "@/layout/Page";
import { Panel } from "@/components/ui/Panel";
import { Badge } from "@/components/ui/Badge";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { useProvingBatches, useProvingRuns } from "@/lib/api/hooks";
import type { ProvingBatch, ProvingVariantSummary } from "@/lib/api/types";
import { humanise } from "@/lib/format";

const pct = (x: number | null | undefined) => (x === null || x === undefined ? "—" : `${Math.round(x * 100)} %`);

const VARIANT_LABEL: Record<string, string> = {
  multi_agent: "AEGIS (multi-agent)",
  alert_baseline: "Alert-only baseline",
};

function Scoreboard({ b }: { b: ProvingBatch }) {
  const rows = Object.entries(b.summary) as [string, ProvingVariantSummary][];
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <thead className="text-left text-ink-3">
          <tr>
            <th className="py-1 pr-3 font-normal">Variant</th>
            <th className="py-1 pr-3 text-right font-normal" title="Concluded, and the conclusion is right">Root cause</th>
            <th className="py-1 pr-3 text-right font-normal" title="The top hypothesis is right, concluded or escalated">Leading</th>
            <th className="py-1 pr-3 text-right font-normal">Concluded</th>
            <th className="py-1 pr-3 text-right font-normal" title="Concluded with a wrong root cause">False</th>
            <th className="py-1 pr-3 text-right font-normal">Action</th>
            <th className="py-1 pr-3 text-right font-normal" title="Brier score of the leading hypothesis' confidence (lower is better)">Brier</th>
            <th className="py-1 pr-3 text-right font-normal">Errors</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([v, s]) => (
            <tr key={v} className="border-t border-line/50">
              <td className="py-1 pr-3">{VARIANT_LABEL[v] ?? v}</td>
              <td className="py-1 pr-3 text-right font-mono">{pct(s.root_cause_accuracy)}</td>
              <td className="py-1 pr-3 text-right font-mono">{pct(s.leading_accuracy)}</td>
              <td className="py-1 pr-3 text-right font-mono">{pct(s.conclusion_rate)}</td>
              <td className={`py-1 pr-3 text-right font-mono ${s.false_conclusions ? "text-critical" : ""}`}>{s.false_conclusions}</td>
              <td className="py-1 pr-3 text-right font-mono">{pct(s.action_accuracy)}</td>
              <td className="py-1 pr-3 text-right font-mono">{s.brier ?? "—"}</td>
              <td className={`py-1 pr-3 text-right font-mono ${s.errors ? "text-critical" : ""}`}>{s.errors}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Runs({ batch }: { batch: string }) {
  const q = useProvingRuns(batch);
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  if (!q.data) return <Skeleton className="h-40" />;
  const runs = q.data.filter((r) => r.variant === "multi_agent");
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <thead className="text-left text-ink-3">
          <tr>
            <th className="py-1 pr-3 font-normal">Scenario</th>
            <th className="py-1 pr-3 font-normal">Ground truth</th>
            <th className="py-1 pr-3 font-normal">Leading hypothesis</th>
            <th className="py-1 pr-3 text-right font-normal">Confidence</th>
            <th className="py-1 pr-3 font-normal">Outcome</th>
            <th className="py-1 font-normal">Proposed actions</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((r) => {
            const s = r.scores;
            return (
              <tr key={r.scenario} className="border-t border-line/50 align-top">
                <td className="py-1 pr-3 font-mono">{r.scenario}</td>
                <td className="py-1 pr-3 text-ink-2">
                  {humanise(r.ground_truth.fault_class)} in {r.ground_truth.service}
                </td>
                <td className="py-1 pr-3">
                  {r.status !== "completed" ? (
                    <span className="text-critical">{s.error ?? "error"}</span>
                  ) : (
                    <span className="inline-flex flex-wrap items-center gap-1">
                      <Badge tone={s.leading_correct ? "healthy" : "critical"}>{s.leading_correct ? "right" : "wrong"}</Badge>
                      {s.fault_class ? `${humanise(s.fault_class)} in ${s.service}` : "none"}
                    </span>
                  )}
                </td>
                <td className="py-1 pr-3 text-right font-mono">{s.confidence == null ? "—" : `${Math.round(s.confidence * 100)} %`}</td>
                <td className="py-1 pr-3">
                  <Badge tone={s.false_conclusion ? "critical" : s.concluded ? "signal" : "warning"}>
                    {s.false_conclusion ? "false conclusion" : s.concluded ? "concluded" : "escalated"}
                  </Badge>
                </td>
                <td className="py-1">
                  <span className="font-mono">{s.actions?.length ? s.actions.join(", ") : "none"}</span>
                  {s.action_correct != null && (
                    <span className={`ml-1 ${s.action_correct ? "text-healthy" : "text-critical"}`}>
                      {s.action_correct ? "✔" : "✘"}
                    </span>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** Scored benchmark runs published by `aegis prove --publish`. Read-only: running a batch is a CLI step. */
export function ProvingGroundPage() {
  const q = useProvingBatches();
  const [picked, setPicked] = useState<string>("");
  const batches = q.data ?? [];
  const current = batches.find((b) => b.batch === picked) ?? batches[0];
  return (
    <Page
      title="Proving Ground"
      lede="Seeded fault scenarios run through the real investigation graph and scored against ground truth and an alert-only baseline. Telemetry here is synthetic; nothing is executed."
    >
      {q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !q.data ? (
        <Skeleton className="h-60" />
      ) : !current ? (
        <EmptyState
          title="No published batches"
          description="Run `aegis prove --publish` (see docs/evaluation/proving-ground.md) to score the scenario catalogue."
        />
      ) : (
        <>
          <Panel
            title="Scoreboard"
            meta={`${current.batch} · ${current.scenarios} scenarios · provider ${current.providers.join(", ") || "none recorded"}`}
            actions={
              batches.length > 1 ? (
                <label className="flex items-center gap-2 text-xs text-ink-3">
                  Batch
                  <select
                    className="h-7 rounded-xs border border-line bg-surface px-2 text-xs text-ink"
                    value={current.batch}
                    onChange={(e) => setPicked(e.target.value)}
                  >
                    {batches.map((b) => (
                      <option key={b.batch} value={b.batch}>{b.batch}</option>
                    ))}
                  </select>
                </label>
              ) : undefined
            }
          >
            <Scoreboard b={current} />
          </Panel>
          <Panel title="Scenarios (AEGIS)">
            <Runs batch={current.batch} />
          </Panel>
        </>
      )}
    </Page>
  );
}
