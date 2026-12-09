import { useEffect, useRef } from "react";
import { Button } from "@/components/ui/Button";
import { EmptyState, ErrorState, SkeletonLines } from "@/components/ui/States";
import { StatusGlyph } from "@/components/ui/StatusGlyph";
import { useReplay } from "@/lib/api/hooks";
import type { Evidence } from "@/lib/api/types";
import { hasRole, useAuth } from "@/stores/auth";
import { toast } from "@/stores/toast";
import { fmtTime, verdictGlyph } from "@/lib/format";
import { cn } from "@/lib/cn";

const REPLAYABLE = new Set(["metric", "log", "trace", "change", "k8s"]);

/** The Evidence Ledger: every observation AEGIS used, with its query, window and digest, re-runnable. */
export function Ledger({ evidence, loading, error, focus }: { evidence: Evidence[] | undefined; loading: boolean; error: unknown; focus: string | null }) {
  const user = useAuth((s) => s.user);
  const replay = useReplay();
  const refs = useRef(new Map<string, HTMLLIElement>());
  useEffect(() => {
    if (focus) refs.current.get(focus)?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [focus, evidence]);
  if (error) return <ErrorState error={error} />;
  if (loading) return <SkeletonLines lines={10} />;
  if (!evidence?.length) return <EmptyState title="No evidence recorded" description="Evidence appears as agents query telemetry." />;
  return (
    <ol className="divide-y divide-line">
      {evidence.map((e) => (
        <li
          key={e.key}
          ref={(el) => { if (el) refs.current.set(e.key, el); }}
          className={cn("px-1 py-2 text-xs", focus === e.key && "bg-signal-dim/40 outline outline-signal/50")}
        >
          <div className="flex items-center gap-2">
            <StatusGlyph status={verdictGlyph(e.verdict)} label={e.verdict} />
            <span className="font-mono text-ink">{e.key}</span>
            <span className="font-mono text-ink-3">{e.kind} · {e.template ?? e.source}</span>
            <span className="ml-auto font-mono text-micro text-ink-3">{e.captured_by} · {fmtTime(e.captured_at)}</span>
          </div>
          <p className="mt-1 text-ink-2">{e.summary}</p>
          {REPLAYABLE.has(e.kind) && (
            <details className="mt-1">
              <summary className="cursor-pointer text-micro text-ink-3">query · window · digest</summary>
              <pre className="mt-1 overflow-x-auto rounded-xs bg-surface-2 p-2 font-mono text-micro whitespace-pre-wrap text-ink-2">{e.query}</pre>
              <p className="mt-1 font-mono text-micro text-ink-3">
                {fmtTime(e.window_start)}–{fmtTime(e.window_end)} · sha256 {e.result_digest.slice(0, 12)}
                {e.replay_count > 0 && (
                  <> · replayed {e.replay_count}× ({e.last_replay_digest === e.result_digest ? "match" : "differs"})</>
                )}
              </p>
              {hasRole(user, "responder") && (
                <Button
                  size="sm"
                  className="mt-1"
                  loading={replay.isPending && replay.variables === e.key}
                  onClick={() =>
                    replay.mutate(e.key, {
                      onSuccess: (r) =>
                        toast({
                          tone: r.match ? "healthy" : "warning",
                          title: r.match ? `${e.key}: replay matches` : `${e.key}: replay differs`,
                          description: r.match ? "Same query, same window, same result digest." : `Now: ${r.summary_now}`,
                        }),
                      onError: (err) => toast({ tone: "critical", title: "Replay failed", description: (err as Error).message }),
                    })
                  }
                >
                  Replay
                </Button>
              )}
            </details>
          )}
        </li>
      ))}
    </ol>
  );
}
