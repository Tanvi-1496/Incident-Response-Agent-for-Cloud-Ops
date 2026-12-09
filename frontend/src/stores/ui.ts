import { create } from "zustand";
import { persist } from "zustand/middleware";

interface UiState {
  railExpanded: boolean;
  mobileNavOpen: boolean;
  paletteOpen: boolean;
  toggleRail: () => void;
  setMobileNav: (open: boolean) => void;
  setPalette: (open: boolean) => void;
}

export const useUi = create<UiState>()(
  persist(
    (set) => ({
      railExpanded: true,
      mobileNavOpen: false,
      paletteOpen: false,
      toggleRail: () => set((s) => ({ railExpanded: !s.railExpanded })),
      setMobileNav: (open) => set({ mobileNavOpen: open }),
      setPalette: (open) => set({ paletteOpen: open }),
    }),
    { name: "aegis.ui", partialize: (s) => ({ railExpanded: s.railExpanded }) },
  ),
);
