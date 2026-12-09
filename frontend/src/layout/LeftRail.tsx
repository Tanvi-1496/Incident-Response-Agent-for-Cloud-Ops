import { NavLink } from "react-router";
import { PanelLeftClose, PanelLeftOpen } from "lucide-react";
import { cn } from "@/lib/cn";
import { useUi } from "@/stores/ui";
import { Wordmark, LogoMark } from "@/components/brand/Logo";
import { NAV } from "./nav";

export function NavList({ expanded, onNavigate }: { expanded: boolean; onNavigate?: () => void }) {
  return (
    <nav aria-label="Primary" className="flex flex-col gap-4 px-2 py-3">
      {NAV.map((group) => (
        <div key={group.label} className="flex flex-col gap-0.5">
          {expanded ? (
            <span className="label-micro px-2 pb-1">{group.label}</span>
          ) : (
            <span aria-hidden="true" className="mx-auto mb-1 h-px w-5 bg-line" />
          )}
          {group.items.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              onClick={onNavigate}
              title={expanded ? undefined : label}
              className={({ isActive }) =>
                cn(
                  "relative flex h-8 items-center gap-2.5 rounded-xs px-2 text-sm text-ink-2 hover:bg-surface-2 hover:text-ink",
                  isActive && "bg-surface-2 text-ink before:absolute before:top-1.5 before:bottom-1.5 before:left-0 before:w-0.5 before:bg-signal",
                  !expanded && "justify-center",
                )
              }
            >
              <Icon size={16} aria-hidden />
              <span className={cn(!expanded && "sr-only")}>{label}</span>
            </NavLink>
          ))}
        </div>
      ))}
    </nav>
  );
}

export function LeftRail() {
  const { railExpanded, toggleRail } = useUi();
  return (
    <aside
      className={cn(
        "no-print sticky top-0 hidden h-dvh shrink-0 flex-col border-r border-line bg-canvas md:flex",
        "transition-[width] duration-[var(--dur-2)]",
        railExpanded ? "w-[232px]" : "w-14",
      )}
    >
      <div className={cn("flex h-12 items-center border-b border-line", railExpanded ? "px-4" : "justify-center")}>
        {railExpanded ? <Wordmark /> : <LogoMark size={22} />}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        <NavList expanded={railExpanded} />
      </div>
      <button
        type="button"
        onClick={toggleRail}
        aria-label={railExpanded ? "Collapse navigation" : "Expand navigation"}
        className="flex h-10 items-center justify-center gap-2 border-t border-line text-xs text-ink-3 hover:text-ink"
      >
        {railExpanded ? <PanelLeftClose size={16} aria-hidden /> : <PanelLeftOpen size={16} aria-hidden />}
        {railExpanded && "Collapse"}
      </button>
    </aside>
  );
}
