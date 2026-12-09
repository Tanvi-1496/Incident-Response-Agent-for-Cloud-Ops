import { Panel } from "@/components/ui/Panel";
import { Badge } from "@/components/ui/Badge";
import { EmptyState, ErrorState, SkeletonLines } from "@/components/ui/States";
import { StatusGlyph } from "@/components/ui/StatusGlyph";
import type { Hypothesis } from "@/lib/api/types";
import { humanise, verdictGlyph } from "@/lib/format";
import { EvidenceChip } from "./EvidenceChip";

function ConfidenceBar({ prior, posterior }: { prior: number; posterior: number }) {
  return (
    <div className="relative h-1.5 w-full rounded-full bg-surface-3" aria-hidden="true">
      <div className="absolute inset-y-0 left-0 rounded-full bg-signal" style={{ width: `${posterior * 100}%` }} />
      <div className="absolute -top-0.5 h-2.5 w-px bg-ink-2" style={{ left: `${prior * 100}%` }} title="prior" />
    </div>
  );
}

/** Competing hypotheses, ranked, with the falsification tests each faced. Refuted ones stay visible. */
export function Tribunal({ hypotheses, loading, error, escalation, onEvidence }: {
  hypotheses: Hypothesis[] | undefined;
  loading: boolean;
  error: unknown;
  escalation?: string;
  onEvidence: (k: string) => void;
}) {
  const ranked = [...(hypotheses ?? [])].sort((a, b) => b.confidence - a.confidence);
  return (
    <Panel title="Hypothesis tribunal" meta={hypotheses ? `${hypotheses.length} hypotheses` : undefined}>
      {error ? <ErrorState error={error} /> : loading ? <SkeletonLines lines={6} /> : ranked.length === 0 ? (
        <EmptyState title="No hypotheses yet" description={escalation ?? "The RCA agent proposes hypotheses after the specialists report."} />
      ) : (
        <ol className="flex flex-col gap-3">
          {ranked.map((h) => {
            const done = h.tests.filter((t) => t.outcome !== "pending");
            return (
              <li
                key={h.id}
                className={`rounded-sm border p-3 ${h.is_root_cause ? "border-signal/60 bg-signal-dim/30" : "border-line"} ${h.status === "refuted" ? "opacity-60" : ""}`}
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-xs text-ink-3">{h.label}</span>
                  <span className="text-sm font-medium text-ink">{h.title}</span>
                  {h.is_root_cause && <Badge tone="signal">root cause</Badge>}
                  <Badge tone={h.status === "survived" ? "healthy" : h.status === "refuted" ? "critical" : "warning"}>
                    {h.status === "survived" ? "survived falsification" : h.status}
                  </Badge>
                  <Badge tone={h.relation === "supported_cause" ? "info" : "neutral"}>
                    {h.relation === "supported_cause" ? "supported cause" : "correlated only"}
                  </Badge>
                  <span className="ml-auto font-mono text-sm tabular-nums text-ink">
                    {h.confidence.toFixed(2)}
                    <span className="text-micro text-ink-3"> · prior {h.prior.toFixed(2)} · {done.length} tests</span>
                  </span>
                </div>
                <div className="mt-2"><ConfidenceBar prior={h.prior} posterior={h.confidence} /></div>
                <p className="mt-2 text-xs text-ink-2">{h.statement}</p>
                <div className="mt-2 flex flex-wrap items-center gap-1 text-micro text-ink-3">
                  <span className="font-mono">{humanise(h.fault_class)} · {h.component}</span>
                  {h.supporting.map((k) => <EvidenceChip key={k} k={k} tone="support" onClick={onEvidence} />)}
                  {h.contradicting.map((k) => <EvidenceChip key={k} k={k} tone="contra" onClick={onEvidence} />)}
                </div>
                {h.tests.length > 0 && (
                  <ul className="mt-2 divide-y divide-line border-t border-line">
                    {h.tests.map((t) => (
                      <li key={t.id} className="flex items-start gap-2 py-1.5 text-xs">
                        <StatusGlyph status={verdictGlyph(t.outcome)} label={t.outcome} />
                        <span className="font-mono text-ink-2">{humanise(t.template)}</span>
                        <span className="min-w-0 flex-1 text-ink-3">{t.rationale}</span>
                        {t.evidence_key && <EvidenceChip k={t.evidence_key} onClick={onEvidence} />}
                      </li>
                    ))}
                  </ul>
                )}
              </li>
            );
          })}
        </ol>
      )}
    </Panel>
  );
}
