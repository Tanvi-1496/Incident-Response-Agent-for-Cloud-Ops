import { cn } from "@/lib/cn";
import { MODE_LABEL, type DataMode } from "@/lib/domain";

/** Data provenance marker. Shown whenever data is not from live production telemetry. */
export function ModeBanner({ mode, className }: { mode: DataMode; className?: string }) {
  if (mode === "live") return null;
  return (
    <span
      className={cn(
        "inline-flex h-6 items-center gap-1.5 rounded-xs border px-2 font-mono text-micro tracking-[0.06em] uppercase",
        mode === "demo" && "border-copper/50 text-copper",
        mode === "replay" && "border-info/50 text-info",
        mode === "offline" && "border-warning/50 text-warning",
        className,
      )}
      title="Where this data comes from"
    >
      <span aria-hidden="true">◇</span>
      {MODE_LABEL[mode]}
    </span>
  );
}
