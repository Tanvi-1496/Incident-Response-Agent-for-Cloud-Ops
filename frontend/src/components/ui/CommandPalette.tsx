import { Command } from "cmdk";
import { useEffect } from "react";
import { useNavigate } from "react-router";
import * as RDialog from "@radix-ui/react-dialog";
import { ALL_NAV_ITEMS } from "@/layout/nav";
import { useUi } from "@/stores/ui";

export interface PaletteAction {
  id: string;
  label: string;
  group: string;
  run: () => void;
}

/** Ctrl/⌘+K palette. Navigation is built in; pages register extra actions through `actions`. */
export function CommandPalette({ actions = [] }: { actions?: PaletteAction[] }) {
  const { paletteOpen, setPalette } = useUi();
  const navigate = useNavigate();

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPalette(!useUi.getState().paletteOpen);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [setPalette]);

  const go = (to: string) => {
    setPalette(false);
    void navigate(to);
  };

  return (
    <RDialog.Root open={paletteOpen} onOpenChange={setPalette}>
      <RDialog.Portal>
        <RDialog.Overlay className="fixed inset-0 z-40 bg-black/50" />
        <RDialog.Content className="fixed top-[18vh] left-1/2 z-50 w-[560px] max-w-[92vw] -translate-x-1/2 rounded-sm border border-line bg-surface-2 shadow-pop">
          <RDialog.Title className="sr-only">Command palette</RDialog.Title>
          <RDialog.Description className="sr-only">Search pages and actions</RDialog.Description>
          <Command label="Command palette" className="flex flex-col">
            <Command.Input
              autoFocus
              placeholder="Go to a page, or run an action…"
              className="h-11 border-b border-line bg-transparent px-4 text-base text-ink outline-none placeholder:text-ink-3"
            />
            <Command.List className="max-h-[50vh] overflow-auto p-2">
              <Command.Empty className="px-2 py-6 text-center text-sm text-ink-3">No matches.</Command.Empty>
              <Command.Group heading="Navigate" className="[&_[cmdk-group-heading]]:label-micro [&_[cmdk-group-heading]]:px-2 [&_[cmdk-group-heading]]:py-1">
                {ALL_NAV_ITEMS.map((item) => (
                  <Command.Item
                    key={item.to}
                    value={`go ${item.label}`}
                    onSelect={() => go(item.to)}
                    className="flex h-8 cursor-pointer items-center gap-2 rounded-xs px-2 text-sm text-ink-2 data-[selected=true]:bg-surface-3 data-[selected=true]:text-ink"
                  >
                    <item.icon size={14} aria-hidden />
                    {item.label}
                  </Command.Item>
                ))}
              </Command.Group>
              {actions.length > 0 && (
                <Command.Group heading="Actions" className="[&_[cmdk-group-heading]]:label-micro [&_[cmdk-group-heading]]:px-2 [&_[cmdk-group-heading]]:py-1">
                  {actions.map((a) => (
                    <Command.Item
                      key={a.id}
                      value={`${a.group} ${a.label}`}
                      onSelect={() => {
                        setPalette(false);
                        a.run();
                      }}
                      className="flex h-8 cursor-pointer items-center rounded-xs px-2 text-sm text-ink-2 data-[selected=true]:bg-surface-3 data-[selected=true]:text-ink"
                    >
                      {a.label}
                    </Command.Item>
                  ))}
                </Command.Group>
              )}
            </Command.List>
          </Command>
        </RDialog.Content>
      </RDialog.Portal>
    </RDialog.Root>
  );
}
