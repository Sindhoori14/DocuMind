import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import OrganizationSettingsPage from "@/app/(dashboard)/settings/organization/page";
import { useAuthStore } from "@/stores/auth-store";

describe("OrganizationSettingsPage copy invite token", () => {
  beforeEach(() => {
    useAuthStore.getState().clearSession();
    vi.restoreAllMocks();
  });

  it("copies newly created invitation token to clipboard", async () => {
    const user = userEvent.setup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });

    useAuthStore.getState().setSession("tok", {
      id: "u1",
      email: "owner@acme.com",
      full_name: "Owner User",
      is_active: true,
      active_organization: { id: "org-1", name: "Acme", slug: "acme", org_role: "owner" },
    });

    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((_url: string, init?: RequestInit) => {
        if (init?.method === "POST") {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                id: "inv-1",
                organization_id: "org-1",
                email: "new@acme.com",
                org_role: "member",
                status: "pending",
                expires_at: "2026-12-31T00:00:00Z",
                invite_token: "raw-invite-secret",
              }),
              { status: 201 },
            ),
          );
        }
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }),
    );

    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <OrganizationSettingsPage />
      </QueryClientProvider>,
    );

    await user.type(screen.getByLabelText("Email Address"), "new@acme.com");
    await user.click(screen.getByRole("button", { name: "Create Invite" }));

    const copyBtn = await screen.findByRole("button", { name: "Copy Token" });
    await user.click(copyBtn);

    expect(writeText).toHaveBeenCalledWith("raw-invite-secret");
    expect(await screen.findByRole("button", { name: "Copied!" })).toBeInTheDocument();
  });
});
