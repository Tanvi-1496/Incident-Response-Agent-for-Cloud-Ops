import * as RTabs from "@radix-ui/react-tabs";
import * as RTooltip from "@radix-ui/react-tooltip";
import * as RDialog from "@radix-ui/react-dialog";
import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

/* ---------- Tabs ---------- */
export const Tabs = RTabs.Root;
export function TabsList({ className, children, label }: { className?: string; children: ReactNode; label: string }) {
  return (
    <RTabs.List aria-label={label} className={cn("flex h-9 items-end gap-4 border-b border-line px-3", className)}>
      {children}
    </RTabs.List>
  );
}
export function Tab({ value, children }: { value: string; children: ReactNode }) {
  return (
    <RTabs.Trigger
      value={value}
      className={cn(
        "-mb-px h-9 border-b-2 border-transparent text-sm text-ink-3 hover:text-ink",
        "data-[state=active]:border-signal data-[state=active]:text-ink",
      )}
    >
      {children}
    </RTabs.Trigger>
  );
}
export const TabPanel = RTabs.Content;

/* ---------- Tooltip ---------- */
export const TooltipProvider = RTooltip.Provider;
export function Tooltip({ content, children }: { content: ReactNode; children: ReactNode }) {
  return (
    <RTooltip.Root delayDuration={400}>
      <RTooltip.Trigger asChild>{children}</RTooltip.Trigger>
      <RTooltip.Portal>
        <RTooltip.Content
          sideOffset={6}
          className="z-50 max-w-xs rounded-xs border border-line bg-surface-3 px-2 py-1 text-xs text-ink shadow-pop"
        >
          {content}
        </RTooltip.Content>
      </RTooltip.Portal>
    </RTooltip.Root>
  );
}

/* ---------- Dialog ---------- */
interface DialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: ReactNode;
  children?: ReactNode;
  footer?: ReactNode;
  wide?: boolean;
}
export function Dialog({ open, onOpenChange, title, description, children, footer, wide }: DialogProps) {
  return (
    <RDialog.Root open={open} onOpenChange={onOpenChange}>
      <RDialog.Portal>
        <RDialog.Overlay className="fixed inset-0 z-40 bg-black/60" />
        <RDialog.Content
          className={cn(
            "fixed top-1/2 left-1/2 z-50 flex max-h-[85dvh] w-[92vw] -translate-x-1/2 -translate-y-1/2 flex-col",
            "rounded-sm border border-line bg-surface-2 shadow-pop",
            wide ? "max-w-3xl" : "max-w-lg",
          )}
        >
          <div className="border-b border-line px-4 py-3">
            <RDialog.Title className="text-lg font-medium">{title}</RDialog.Title>
            {description ? (
              <RDialog.Description className="mt-1 text-sm text-ink-2">{description}</RDialog.Description>
            ) : (
              <RDialog.Description className="sr-only">{title}</RDialog.Description>
            )}
          </div>
          <div className="min-h-0 overflow-auto px-4 py-3">{children}</div>
          {footer && <div className="flex justify-end gap-2 border-t border-line px-4 py-3">{footer}</div>}
        </RDialog.Content>
      </RDialog.Portal>
    </RDialog.Root>
  );
}
