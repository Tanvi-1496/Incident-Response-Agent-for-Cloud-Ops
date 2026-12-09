import { create } from "zustand";

export type ToastTone = "info" | "healthy" | "warning" | "critical" | "signal";

export interface Toast {
  id: number;
  title: string;
  description?: string;
  tone: ToastTone;
  /** Optional in-app link (e.g. an incident). */
  href?: string;
}

interface ToastState {
  toasts: Toast[];
  push: (t: Omit<Toast, "id">) => number;
  dismiss: (id: number) => void;
}

let next = 1;

export const useToasts = create<ToastState>((set, get) => ({
  toasts: [],
  push: (t) => {
    const id = next++;
    set({ toasts: [...get().toasts.slice(-4), { ...t, id }] });
    // Errors stay until dismissed; everything else clears after 6 s.
    if (t.tone !== "critical") setTimeout(() => get().dismiss(id), 6000);
    return id;
  },
  dismiss: (id) => set({ toasts: get().toasts.filter((x) => x.id !== id) }),
}));

export const toast = (t: Omit<Toast, "id">) => useToasts.getState().push(t);
