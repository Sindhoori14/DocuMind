import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import OrganizationSettingsPage from "@/app/(dashboard)/settings/organization/page";
import { useAuthStore } from "@/stores/auth-store";

describe("OrganizationSettingsPage organization rename", () => {
  beforeEach(() => {
    useAuthStore.getState().clearSession();
    vi.restoreAllMocks();
  });

  it("updates organization name and syncs auth store", async () => {
    const user = userEvent.setup();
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
        if (init?.method === "PATCH") {
          return Promise.resolve(
            new Response(JSON.stringify({ id: "org-1", name: "Acme Global", slug: "acme" }), {
              status: 200,
            }),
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

    const input = screen.getByLabelText("Organization Name");
    await user.clear(input);
    await user.type(input, "Acme Global");
    await user.click(screen.getByRole("button", { name: "Save Organization" }));

    expect(await screen.findByText("Organization name updated.")).toBeInTheDocument();
    expect(useAuthStore.getState().user?.active_organization?.name).toBe("Acme Global");
  });
});
