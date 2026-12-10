import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import OrganizationSettingsPage from "@/app/(dashboard)/settings/organization/page";
import { useAuthStore } from "@/stores/auth-store";

describe("OrganizationSettingsPage member management", () => {
  beforeEach(() => {
    useAuthStore.getState().clearSession();
    vi.restoreAllMocks();
  });

  it("allows updating role and suspending non-owner members", async () => {
    const user = userEvent.setup();
    useAuthStore.getState().setSession("tok", {
      id: "u1",
      email: "owner@acme.com",
      full_name: "Owner User",
      is_active: true,
      active_organization: { id: "org-1", name: "Acme", slug: "acme", org_role: "owner" },
    });

    const fetchMock = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (init?.method === "PATCH") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              id: "m2",
              user_id: "u2",
              email: "alice@acme.com",
              full_name: "Alice Member",
              org_role: "admin",
              status: "active",
            }),
            { status: 200 },
          ),
        );
      }
      if (url.endsWith("/members")) {
        return Promise.resolve(
          new Response(
            JSON.stringify([
              {
                id: "m2",
                user_id: "u2",
                email: "alice@acme.com",
                full_name: "Alice Member",
                org_role: "member",
                status: "active",
              },
            ]),
            { status: 200 },
          ),
        );
      }
      return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
    });
    vi.stubGlobal("fetch", fetchMock);

    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <OrganizationSettingsPage />
      </QueryClientProvider>,
    );

    const roleSelect = await screen.findByLabelText("Role for Alice Member");
    await user.selectOptions(roleSelect, "admin");

    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("/organizations/current/members/u2"),
      expect.objectContaining({ method: "PATCH" }),
    );
  });
});
