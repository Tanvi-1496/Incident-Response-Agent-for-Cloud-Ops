import { useState } from "react";
import { Badge, type Tone } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Primitives";
import { StatusGlyph } from "@/components/ui/StatusGlyph";
import { useDecision } from "@/lib/api/hooks";
import type { Action } from "@/lib/api/types";
import { fmtDateTime, humanise, verdictGlyph } from "@/lib/format";
import { hasRole, useAuth, type Role } from "@/stores/auth";
import { toast } from "@/stores/toast";
import { useNow } from "@/lib/useNow";
import { EvidenceChip } from "./EvidenceChip";

const TIER_TONE: Record<string, Tone> = { LOW: "healthy", MEDIUM: "warning", HIGH: "critical", CRITICAL: "critical" };

/** A remediation proposal: what, why, how risky, RCI with its reasons, pre-flight, decision, outcome. */
export function ActionCard({ action: a, incidentKey, onEvidence }: { action: Action; incidentKey: string; onEvidence: (k: string) => void }) {
  const user = useAuth((s) => s.user);
  const decide = useDecision(incidentKey);
  const [mode, setMode] = useState<"approve" | "reject" | null>(null);
  const [reason, setReason] = useState("");
  const [authorise, setAuthorise] = useState(false);
  const now = useNow();
  const pending = a.status === "approval_pending";
  const expired = !!a.approval_expires_at && Date.parse(a.approval_expires_at) < now;
  const canApprove = pending && !expired && !!a.required_role && hasRole(user, a.required_role as Role);
  const high = a.risk_tier === "HIGH";
  const ver = a.result?.verification;
  const valid = mode === "reject" ? reason.trim().length >= 3 : !high || (authorise && reason.trim().length >= 10);

  const submit = () =>
    decide.mutate(
      { action: a, decision: mode!, reason: reason.trim(), authoriseHigh: authorise },
      {
        onSuccess: () => {
          toast({ tone: mode === "approve" ? "signal" : "info", title: `${a.key} ${mode === "approve" ? "approved" : "rejected"}`, description: mode === "approve" ? "Warden will execute it and AEGIS will verify recovery." : undefined });
          setMode(null);
          setReason("");
        },
        onError: (e) => toast({ tone: "critical", title: "Decision refused", description: (e as Error).message }),
      },
    );

  return (
    <article className={`rounded-sm border p-3 ${pending ? "border-warning/60" : "border-line"}`} aria-label={`${a.key} ${a.action_type}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-xs text-ink-3">{a.key}</span>
        <span className="text-sm font-medium text-ink">{a.title || humanise(a.action_type)}</span>
        <span className="font-mono text-xs text-ink-2">{a.target.namespace}/{a.target.name}</span>
        {Object.keys(a.params).length > 0 && <span className="font-mono text-micro text-ink-3">{JSON.stringify(a.params)}</span>}
        {a.risk_tier && <Badge tone={TIER_TONE[a.risk_tier]} mono>{a.risk_tier}</Badge>}
        <Badge tone={pending ? "warning" : a.status === "verified" ? "healthy" : a.status.includes("fail") || a.status === "unverified" ? "critical" : "neutral"}>
          {humanise(a.status)}
        </Badge>
        {a.rci && <span className="ml-auto font-mono text-sm text-ink">RCI {a.rci.score}<span className="text-micro text-ink-3"> /100 · {a.rci.band}</span></span>}
      </div>
      <p className="mt-2 text-xs text-ink-2">{a.rationale}</p>
      <p className="mt-1 text-xs text-ink-3">Expected: {a.expected_benefit} · Side effects: {a.side_effects} · {a.reversible ? "reversible" : "not reversible"}</p>
      {a.evidence.length > 0 && (
        <div className="mt-1 flex flex-wrap gap-1">{a.evidence.map((k) => <EvidenceChip key={k} k={k} onClick={onEvidence} />)}</div>
      )}

      {a.rci && (
        <details className="mt-2">
          <summary className="cursor-pointer text-micro text-ink-3">Why RCI {a.rci.score}?</summary>
          <table className="mt-1 w-full text-xs">
            <tbody>
              {a.rci.components.map((c) => (
                <tr key={c.name} className="border-b border-line">
                  <td className="py-1 font-mono text-ink-2">{c.name}</td>
                  <td className="py-1 text-right font-mono tabular-nums text-ink">{c.value.toFixed(2)}</td>
                  <td className="py-1 text-right font-mono text-micro text-ink-3">×{c.weight.toFixed(2)}</td>
                  <td className="py-1 pl-3 text-ink-3">{c.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}

      {a.preflight && (
        <details className="mt-1" open={pending}>
          <summary className="cursor-pointer text-micro text-ink-3">
            Pre-flight {a.preflight.ok ? "passed" : a.preflight.error ? "unavailable" : "failed"}
            {a.preflight.executor && ` · ${a.preflight.executor} executor`}
            {a.preflight.simulated && " (local simulation)"}
          </summary>
          {a.preflight.error && <p className="mt-1 text-xs text-critical">{a.preflight.error}</p>}
          <ul className="mt-1 text-xs">
            {a.preflight.checks.map((c) => (
              <li key={c.name} className="flex gap-2 py-0.5">
                <StatusGlyph status={c.ok ? "healthy" : "critical"} label={c.ok ? "pass" : "fail"} />
                <span className="font-mono text-ink-2">{c.name}</span>
                <span className="text-ink-3">{c.detail}</span>
              </li>
            ))}
          </ul>
        </details>
      )}

      {ver && (
        <div className="mt-2 rounded-xs border border-line p-2">
          <p className="text-xs">
            <StatusGlyph status={verdictGlyph(ver.outcome)} label={ver.outcome} showLabel /> recovery {ver.outcome}, judged {fmtDateTime(ver.judged_at)} against the pre-incident baseline
          </p>
          <ul className="mt-1 text-xs">
            {ver.signals.map((s) => (
              <li key={s.signal} className="flex flex-wrap gap-2 py-0.5">
                <StatusGlyph status={verdictGlyph(s.status)} label={s.status} />
                <span className="font-mono text-ink-2">{s.signal}{s.was_degraded && " *"}</span>
                <span className="text-ink-3">{s.detail}</span>
                {s.evidence && <EvidenceChip k={s.evidence} onClick={onEvidence} />}
              </li>
            ))}
          </ul>
          <p className="mt-1 text-micro text-ink-3">* degraded when the incident was diagnosed</p>
        </div>
      )}

      {pending && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button variant="primary" size="sm" disabled={!canApprove} onClick={() => setMode("approve")}>Approve…</Button>
          <Button variant="ghost" size="sm" disabled={!hasRole(user, "responder") || expired} onClick={() => setMode("reject")}>Reject…</Button>
          <span className="text-micro text-ink-3">
            {expired ? "Approval window expired: re-run pre-flight." : !canApprove ? `Needs the ${a.required_role} role.` : `Approval open until ${fmtDateTime(a.approval_expires_at)}`}
          </span>
        </div>
      )}

      <Dialog
        open={mode !== null}
        onOpenChange={(o) => !o && setMode(null)}
        title={mode === "approve" ? `Approve ${a.key}?` : `Reject ${a.key}?`}
        description={
          mode === "approve"
            ? `${a.title || humanise(a.action_type)} on ${a.target.namespace}/${a.target.name}. Warden re-checks policy and refuses if the target changed since pre-flight.`
            : "The plan ends and the incident is escalated to a human."
        }
        footer={
          <>
            <Button variant="ghost" onClick={() => setMode(null)}>Cancel</Button>
            <Button variant={mode === "approve" ? "primary" : "danger"} disabled={!valid} loading={decide.isPending} onClick={submit}>
              {mode === "approve" ? "Approve and execute" : "Reject"}
            </Button>
          </>
        }
      >
        <label className="flex flex-col gap-1 text-xs text-ink-2">
          Reason {mode === "reject" ? "(required)" : high ? "(required, 10+ characters)" : "(optional)"}
          <textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={3} className="rounded-xs border border-line bg-surface-1 p-2 text-sm text-ink" />
        </label>
        {mode === "approve" && high && (
          <label className="mt-2 flex items-center gap-2 text-xs text-ink">
            <input type="checkbox" checked={authorise} onChange={(e) => setAuthorise(e.target.checked)} />
            I authorise this HIGH-risk action
          </label>
        )}
        {mode === "approve" && <p className="mt-2 font-mono text-micro text-ink-3">approving digest {a.action_digest.slice(0, 16)}…</p>}
      </Dialog>
    </article>
  );
}
