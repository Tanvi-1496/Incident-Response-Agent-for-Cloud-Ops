import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

export type Tone = "neutral" | "signal" | "copper" | "healthy" | "warning" | "critical" | "info" | "resolved";

const TONE: Record<Tone, string> = {
  neutral: "border-line text-ink-2",
  signal: "border-signal/40 bg-signal-dim text-signal",
  copper: "border-copper/40 bg-copper-dim text-copper",
  healthy: "border-healthy/40 bg-healthy-dim text-healthy",
  warning: "border-warning/40 bg-warning-dim text-warning",
  critical: "border-critical/40 bg-critical-dim text-critical",
  info: "border-info/40 bg-info-dim text-info",
  resolved: "border-resolved/40 bg-resolved-dim text-resolved",
};

export function Badge({ tone = "neutral", mono = false, className, children }: {
  tone?: Tone;
  mono?: boolean;
  className?: string;
  children: ReactNode;
}) {
  return (
    <span
      className={cn(
        "inline-flex h-5 items-center gap-1 rounded-xs border px-1.5 text-xs whitespace-nowrap",
        mono && "font-mono tracking-wide",
        TONE[tone],
        className,
      )}
    >
      {children}
    </span>
  );
}

export type Severity = "sev1" | "sev2" | "sev3" | "sev4";

const SEV: Record<Severity, { tone: Tone; glyph: string; solid?: boolean }> = {
  sev1: { tone: "critical", glyph: "◆", solid: true },
  sev2: { tone: "critical", glyph: "◆" },
  sev3: { tone: "warning", glyph: "▲" },
  sev4: { tone: "info", glyph: "■" },
};

export function SeverityBadge({ severity, className }: { severity: Severity; className?: string }) {
  const s = SEV[severity];
  return (
    <Badge
      tone={s.tone}
      mono
      className={cn(s.solid && "border-critical bg-critical text-canvas", className)}
    >
      <span aria-hidden="true">{s.glyph}</span>
      {severity.toUpperCase()}
    </Badge>
  );
}
