import { cn } from "@/lib/cn";
import { LIFECYCLE, STATUS_LABEL, type IncidentStatus } from "@/lib/domain";

/** Horizontal segmented track showing where an incident is in its lifecycle. */
export function LifecycleTrack({ status, className }: { status: IncidentStatus; className?: string }) {
  const index = LIFECYCLE.indexOf(status as (typeof LIFECYCLE)[number]);
  const offTrack = index === -1;
  return (
    <div className={cn("flex flex-col gap-1", className)}>
      <ol className="flex items-center gap-0.5" aria-label="Incident lifecycle">
        {LIFECYCLE.map((step, i) => {
          const done = !offTrack && i < index;
          const current = !offTrack && i === index;
          return (
            <li key={step} className="flex-1" aria-current={current ? "step" : undefined}>
              <span className="sr-only">
                {STATUS_LABEL[step]}
                {done ? " (done)" : current ? " (current)" : ""}
              </span>
              <span
                aria-hidden="true"
                className={cn(
                  "block h-1.5 rounded-[1px] transition-colors duration-[var(--dur-3)]",
                  done && (status === "resolved" ? "bg-resolved" : "bg-ink-2"),
                  current && (status === "resolved" ? "bg-resolved" : "bg-signal"),
                  !done && !current && "bg-surface-3",
                )}
              />
            </li>
          );
        })}
      </ol>
      <span className={cn("font-mono text-xs", offTrack ? "text-warning" : "text-ink-2")}>
        {offTrack ? "▲ " : ""}
        {STATUS_LABEL[status]}
      </span>
    </div>
  );
}
