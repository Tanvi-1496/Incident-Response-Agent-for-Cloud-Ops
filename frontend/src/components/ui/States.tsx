import type { ReactNode } from "react";
import { cn } from "@/lib/cn";
import { Button } from "./Button";

export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden="true" className={cn("rounded-xs bg-surface-3 motion-safe:animate-pulse-soft", className)} />;
}

/** Loading placeholder for a block of text lines. */
export function SkeletonLines({ lines = 3, className }: { lines?: number; className?: string }) {
  return (
    <div className={cn("flex flex-col gap-2", className)} role="status" aria-label="Loading">
      {Array.from({ length: lines }, (_, i) => (
        <Skeleton key={i} className={cn("h-3", i === lines - 1 ? "w-2/3" : "w-full")} />
      ))}
    </div>
  );
}

interface EmptyStateProps {
  title: string;
  /** What will appear here and why it is not here yet. */
  description: ReactNode;
  action?: ReactNode;
  className?: string;
}

export function EmptyState({ title, description, action, className }: EmptyStateProps) {
  return (
    <div className={cn("flex flex-col items-start gap-2 py-6", className)}>
      <span aria-hidden="true" className="font-mono text-ink-3">○ ─ ─ ─</span>
      <p className="text-base font-medium text-ink">{title}</p>
      <div className="max-w-prose text-sm text-ink-2">{description}</div>
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

interface ErrorStateProps {
  title?: string;
  error: unknown;
  onRetry?: () => void;
  className?: string;
}

/** Shows what failed, the server correlation ID when available, and a retry. */
export function ErrorState({ title = "Could not load this data", error, onRetry, className }: ErrorStateProps) {
  const message = error instanceof Error ? error.message : String(error);
  const correlationId = (error as { correlationId?: string } | null)?.correlationId;
  return (
    <div role="alert" className={cn("flex flex-col items-start gap-2 border-l-2 border-critical py-3 pl-3", className)}>
      <p className="font-medium text-critical">◆ {title}</p>
      <p className="text-sm text-ink-2">{message}</p>
      {correlationId && <p className="font-mono text-xs text-ink-3">correlation id {correlationId}</p>}
      {onRetry && (
        <Button size="sm" onClick={onRetry}>
          Retry
        </Button>
      )}
    </div>
  );
}

export function Kbd({ children }: { children: ReactNode }) {
  return (
    <kbd className="inline-flex h-5 min-w-5 items-center justify-center rounded-xs border border-line-strong px-1 font-mono text-micro text-ink-2">
      {children}
    </kbd>
  );
}
