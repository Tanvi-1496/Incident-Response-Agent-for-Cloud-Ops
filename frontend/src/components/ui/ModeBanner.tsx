import { cn } from "@/lib/cn";
import { MODE_LABEL, type DataMode } from "@/lib/domain";

/** Data provenance marker. Shown whenever data is not from live production telemetry. */
export function ModeBanner({ mode, className }: { mode: DataMode; className?: string }) {
  if (mode === "live") return null;
  return (
    <span
      className={cn(
        "inline-flex h-6 shrink-0 items-center gap-1.5 rounded-xs whitespace-nowrap border px-2 font-mono text-micro tracking-[0.06em] uppercase",
        mode === "demo" && "border-copper/50 text-copper",
        mode === "replay" && "border-info/50 text-info",
        mode === "offline" && "border-warning/50 text-warning",
        className,
      )}
      title={`Where this data comes from: ${MODE_LABEL[mode]}`}
    >
      <span aria-hidden="true">◇</span>
      {/* Always visible: on phones the short form ("DEMO"), the full label from the sm breakpoint. */}
      <span className="sm:hidden">{MODE_LABEL[mode].split(" · ")[0]}</span>
      <span className="hidden sm:inline">{MODE_LABEL[mode]}</span>
    </span>
  );
}
