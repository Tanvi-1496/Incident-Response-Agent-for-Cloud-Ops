import { Outlet } from "react-router";
import * as RDialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import { LeftRail, NavList } from "./LeftRail";
import { TopBar } from "./TopBar";
import { CommandPalette } from "@/components/ui/CommandPalette";
import { Toaster } from "@/components/ui/Toaster";
import { useUi } from "@/stores/ui";
import { api } from "@/lib/api/client";
import { useLiveInvalidation } from "@/lib/api/hooks";
import type { DataMode } from "@/lib/domain";
import { Wordmark } from "@/components/brand/Logo";

interface SystemStatus {
  mode: DataMode;
}

export function AppShell() {
  const { mobileNavOpen, setMobileNav } = useUi();
  useLiveInvalidation();
  const status = useQuery({
    queryKey: ["system", "status"],
    queryFn: () => api<SystemStatus>("/system/status"),
    refetchInterval: 30_000,
  });

  return (
    <div className="flex min-h-dvh">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:bg-ink focus:px-3 focus:py-2 focus:text-canvas"
      >
        Skip to content
      </a>
      <LeftRail />
      <RDialog.Root open={mobileNavOpen} onOpenChange={setMobileNav}>
        <RDialog.Portal>
          <RDialog.Overlay className="fixed inset-0 z-40 bg-black/60 md:hidden" />
          <RDialog.Content className="fixed inset-y-0 left-0 z-50 w-[260px] overflow-y-auto border-r border-line bg-canvas md:hidden">
            <RDialog.Title className="flex h-12 items-center border-b border-line px-4">
              <Wordmark />
            </RDialog.Title>
            <RDialog.Description className="sr-only">Primary navigation</RDialog.Description>
            <NavList expanded onNavigate={() => setMobileNav(false)} />
          </RDialog.Content>
        </RDialog.Portal>
      </RDialog.Root>
      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar mode={status.data?.mode ?? null} />
        <main id="main" className="min-w-0 flex-1">
          <Outlet />
        </main>
      </div>
      <CommandPalette />
      <Toaster />
    </div>
  );
}
