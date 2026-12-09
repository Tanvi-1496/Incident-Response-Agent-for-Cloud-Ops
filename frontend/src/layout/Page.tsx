import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

interface PageProps {
  title: string;
  /** Short sentence under the title. */
  lede?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  fullBleed?: boolean;
}

/** Standard page frame: editorial serif title, lede, actions, then content on the 12-column grid. */
export function Page({ title, lede, actions, children, fullBleed }: PageProps) {
  return (
    <div className={cn("mx-auto flex w-full flex-col gap-4 px-4 py-5 md:px-6", !fullBleed && "max-w-[1600px]")}>
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-0">
          <h1 className="font-serif text-display-sm text-ink">{title}</h1>
          {lede && <p className="mt-1 max-w-3xl text-sm text-ink-2">{lede}</p>}
        </div>
        {actions && <div className="ml-auto flex items-center gap-2">{actions}</div>}
      </div>
      {children}
    </div>
  );
}
