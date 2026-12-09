import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

interface PanelProps {
  title?: ReactNode;
  meta?: ReactNode;
  actions?: ReactNode;
  dense?: boolean;
  className?: string;
  bodyClassName?: string;
  children: ReactNode;
  as?: "section" | "div" | "article";
  "aria-label"?: string;
}

/** The basic container. Header uses the micro mono label; elevation comes from tone + hairline. */
export function Panel({ title, meta, actions, dense, className, bodyClassName, children, as = "section", ...rest }: PanelProps) {
  const Tag = as;
  return (
    <Tag className={cn("flex min-w-0 flex-col rounded-sm border border-line bg-surface-1", className)} aria-label={rest["aria-label"]}>
      {(title || actions || meta) && (
        <header className="flex min-h-9 items-center gap-3 border-b border-line px-3">
          {title && <h2 className="label-micro truncate">{title}</h2>}
          {meta && <div className="truncate text-xs text-ink-3">{meta}</div>}
          {actions && <div className="ml-auto flex items-center gap-1">{actions}</div>}
        </header>
      )}
      <div className={cn("min-h-0 flex-1", dense ? "p-2" : "p-3", bodyClassName)}>{children}</div>
    </Tag>
  );
}
