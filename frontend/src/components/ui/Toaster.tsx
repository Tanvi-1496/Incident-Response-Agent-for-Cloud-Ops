import { Link } from "react-router";
import { X } from "lucide-react";
import { cn } from "@/lib/cn";
import { useToasts, type ToastTone } from "@/stores/toast";

const EDGE: Record<ToastTone, string> = {
  info: "border-l-info",
  healthy: "border-l-healthy",
  warning: "border-l-warning",
  critical: "border-l-critical",
  signal: "border-l-signal",
};

export function Toaster() {
  const { toasts, dismiss } = useToasts();
  return (
    <div
      aria-live="polite"
      aria-relevant="additions"
      className="pointer-events-none fixed right-4 bottom-4 z-50 flex w-[360px] max-w-[92vw] flex-col gap-2"
    >
      {toasts.map((t) => (
        <div
          key={t.id}
          role={t.tone === "critical" ? "alert" : "status"}
          className={cn(
            "pointer-events-auto flex items-start gap-3 rounded-sm border border-line border-l-2 bg-surface-2 p-3 shadow-pop",
            EDGE[t.tone],
          )}
        >
          <div className="min-w-0 flex-1">
            <p className="text-sm font-medium text-ink">{t.title}</p>
            {t.description && <p className="mt-0.5 text-xs text-ink-2">{t.description}</p>}
            {t.href && (
              <Link to={t.href} className="mt-1 inline-block text-xs text-signal underline-offset-2 hover:underline">
                Open
              </Link>
            )}
          </div>
          <button
            type="button"
            aria-label="Dismiss notification"
            onClick={() => dismiss(t.id)}
            className="text-ink-3 hover:text-ink"
          >
            <X size={14} aria-hidden="true" />
          </button>
        </div>
      ))}
    </div>
  );
}
