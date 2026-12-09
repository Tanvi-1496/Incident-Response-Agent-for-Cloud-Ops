import type { ReactNode } from "react";
import { cn } from "@/lib/cn";
import { Skeleton } from "./States";

interface StatProps {
  label: string;
  value: ReactNode;
  unit?: string;
  /** Number of observations behind the value. Always shown so small samples are obvious. */
  sampleSize?: number;
  hint?: ReactNode;
  loading?: boolean;
  className?: string;
}

export function Stat({ label, value, unit, sampleSize, hint, loading, className }: StatProps) {
  return (
    <div className={cn("flex min-w-0 flex-col gap-1", className)}>
      <span className="label-micro">{label}</span>
      {loading ? (
        <Skeleton className="h-7 w-24" />
      ) : (
        <span className="flex items-baseline gap-1 font-mono text-[24px] leading-7 font-medium tabular-nums text-ink">
          {value}
          {unit && <span className="text-xs font-normal text-ink-3">{unit}</span>}
        </span>
      )}
      <span className="text-xs text-ink-3">
        {sampleSize !== undefined && <span className="font-mono">n={sampleSize}</span>}
        {sampleSize !== undefined && hint ? " · " : null}
        {hint}
      </span>
    </div>
  );
}
