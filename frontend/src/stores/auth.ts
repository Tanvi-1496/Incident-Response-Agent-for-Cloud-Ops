import { create } from "zustand";

export type Role = "viewer" | "responder" | "approver" | "admin";

export interface CurrentUser {
  id: string;
  username: string;
  display_name: string;
  role: Role;
}

interface AuthState {
  token: string | null;
  user: CurrentUser | null;
  setSession: (token: string, user: CurrentUser) => void;
  clear: () => void;
}

const KEY = "aegis.session";

function load(): Pick<AuthState, "token" | "user"> {
  try {
    const raw = sessionStorage.getItem(KEY);
    if (!raw) return { token: null, user: null };
    const parsed = JSON.parse(raw) as { token: string; user: CurrentUser };
    return { token: parsed.token, user: parsed.user };
  } catch {
    return { token: null, user: null };
  }
}

/**
 * Session lives in sessionStorage (cleared when the tab closes) rather than localStorage,
 * limiting how long a stolen token remains useful. Tokens are short-lived server-side too.
 */
export const useAuth = create<AuthState>((set) => ({
  ...load(),
  setSession: (token, user) => {
    sessionStorage.setItem(KEY, JSON.stringify({ token, user }));
    set({ token, user });
  },
  clear: () => {
    sessionStorage.removeItem(KEY);
    set({ token: null, user: null });
  },
}));

const RANK: Record<Role, number> = { viewer: 0, responder: 1, approver: 2, admin: 3 };

export function hasRole(user: CurrentUser | null, required: Role): boolean {
  return !!user && RANK[user.role] >= RANK[required];
}
