import { LogOut, Menu, Search } from "lucide-react";
import { useNavigate } from "react-router";
import { cn } from "@/lib/cn";
import { Kbd } from "@/components/ui/States";
import { IconButton } from "@/components/ui/Button";
import { ModeBanner } from "@/components/ui/ModeBanner";
import { useStream, type ConnectionState } from "@/lib/sse";
import { useAuth } from "@/stores/auth";
import { useUi } from "@/stores/ui";
import type { DataMode } from "@/lib/domain";

const CONN: Record<ConnectionState, { label: string; cls: string; glyph: string }> = {
  live: { label: "Live", cls: "text-healthy", glyph: "●" },
  connecting: { label: "Connecting", cls: "text-ink-3", glyph: "◐" },
  reconnecting: { label: "Reconnecting", cls: "text-warning", glyph: "▲" },
  offline: { label: "Offline", cls: "text-ink-3", glyph: "○" },
};

export function ConnectionIndicator() {
  const state = useStream((s) => s.state);
  const c = CONN[state];
  return (
    <span className="inline-flex items-center gap-1.5 font-mono text-xs" aria-live="polite">
      <span aria-hidden="true" className={c.cls}>{c.glyph}</span>
      <span className="hidden text-ink-3 sm:inline">stream</span>
      <span className={c.cls}>{c.label.toLowerCase()}</span>
    </span>
  );
}

export function TopBar({ mode }: { mode: DataMode | null }) {
  const { user, clear } = useAuth();
  const { setPalette, setMobileNav } = useUi();
  const navigate = useNavigate();
  return (
    <header className="no-print sticky top-0 z-30 flex h-12 shrink-0 items-center gap-3 border-b border-line bg-canvas/95 px-4 backdrop-blur">
      <IconButton label="Open navigation" className="md:hidden" onClick={() => setMobileNav(true)}>
        <Menu size={16} aria-hidden />
      </IconButton>
      <button
        type="button"
        onClick={() => setPalette(true)}
        aria-label="Search pages and actions"
        className={cn(
          "flex h-8 w-8 shrink-0 items-center justify-center gap-2 rounded-xs border border-line text-left text-sm text-ink-3",
          "sm:w-full sm:max-w-md sm:shrink sm:justify-start sm:px-2.5",
          "hover:border-line-strong",
        )}
      >
        <Search size={14} aria-hidden />
        <span className="hidden flex-1 sm:inline">Search pages and actions</span>
        <span className="hidden gap-1 sm:flex">
          <Kbd>Ctrl</Kbd>
          <Kbd>K</Kbd>
        </span>
      </button>
      <div className="ml-auto flex min-w-0 items-center gap-2 sm:gap-4">
        {mode && <ModeBanner mode={mode} />}
        <ConnectionIndicator />
        {user && (
          <div className="flex items-center gap-2">
            <div className="hidden text-right leading-tight sm:block">
              <div className="text-sm text-ink">{user.display_name}</div>
              <div className="font-mono text-micro text-ink-3 uppercase">{user.role}</div>
            </div>
            <IconButton
              label="Sign out"
              onClick={() => {
                clear();
                void navigate("/login");
              }}
            >
              <LogOut size={16} aria-hidden />
            </IconButton>
          </div>
        )}
      </div>
    </header>
  );
}
