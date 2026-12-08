import { create } from "zustand";
import type { UserSummary } from "@/types/api";

interface AuthState {
  accessToken: string | null;
  user: UserSummary | null;
  activeOrganizationId: string | null;
  setSession: (token: string, user: UserSummary) => void;
  setActiveOrganizationId: (orgId: string) => void;
  clearSession: () => void;
}

export const useAuthStore = create<AuthState>((set) => ({
  accessToken: null,
  user: null,
  activeOrganizationId: null,
  setSession: (token, user) =>
    set({
      accessToken: token,
      user,
      activeOrganizationId: user.active_organization?.id ?? null,
    }),
  setActiveOrganizationId: (orgId) => set({ activeOrganizationId: orgId }),
  clearSession: () =>
    set({
      accessToken: null,
      user: null,
      activeOrganizationId: null,
    }),
}));
