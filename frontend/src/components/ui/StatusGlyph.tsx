import { cn } from "@/lib/cn";

export type Status = "healthy" | "warning" | "critical" | "info" | "running" | "resolved" | "change" | "unknown";

const GLYPH: Record<Status, { glyph: string; color: string; label: string }> = {
  healthy: { glyph: "●", color: "text-healthy", label: "Healthy" },
  warning: { glyph: "▲", color: "text-warning", label: "Warning" },
  critical: { glyph: "◆", color: "text-critical", label: "Critical" },
  info: { glyph: "■", color: "text-info", label: "Info" },
  running: { glyph: "◐", color: "text-signal", label: "Running" },
  resolved: { glyph: "✓", color: "text-resolved", label: "Resolved" },
  change: { glyph: "◇", color: "text-copper", label: "Change" },
  unknown: { glyph: "○", color: "text-ink-3", label: "Unknown" },
};

interface StatusGlyphProps {
  status: Status;
  /** Visible label. When omitted the glyph carries an accessible label instead. */
  label?: string;
  showLabel?: boolean;
  className?: string;
}

/** Shape + colour + label: state is never communicated by colour alone. */
export function StatusGlyph({ status, label, showLabel = false, className }: StatusGlyphProps) {
  const g = GLYPH[status];
  const text = label ?? g.label;
  return (
    <span className={cn("inline-flex items-center gap-1.5", className)}>
      <span
        className={cn(
          "inline-block w-[1em] text-center leading-none",
          g.color,
          status === "running" && "motion-safe:animate-spin-slow",
        )}
        role={showLabel ? undefined : "img"}
        aria-label={showLabel ? undefined : text}
        aria-hidden={showLabel ? true : undefined}
      >
        {g.glyph}
      </span>
      {showLabel && <span className="text-ink-2">{text}</span>}
    </span>
  );
}
