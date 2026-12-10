import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AcceptInvitePage from "@/app/(auth)/accept-invite/page";
import { useAuthStore } from "@/stores/auth-store";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams("token=abc"),
}));

describe("AcceptInvitePage auth prompt", () => {
  beforeEach(() => {
    useAuthStore.getState().clearSession();
  });

  it("prompts unauthenticated users to sign in or register", () => {
    render(<AcceptInvitePage />);
    expect(screen.getByRole("link", { name: "sign in" })).toHaveAttribute("href", "/login");
    expect(screen.getByRole("link", { name: "create an account" })).toHaveAttribute(
      "href",
      "/register",
    );
  });

  it("hides sign-in prompt when authenticated", () => {
    useAuthStore.getState().setSession("tok", {
      id: "u1",
      email: "a@b.com",
      full_name: "A B",
      is_active: true,
      active_organization: null,
    });
    render(<AcceptInvitePage />);
    expect(screen.queryByRole("link", { name: "sign in" })).not.toBeInTheDocument();
  });
});
