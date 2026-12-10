import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import HomePage from "@/app/page";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

describe("UI Foundation", () => {
  it("renders landing links and base primitives", () => {
    render(<HomePage />);
    expect(screen.getByText("DocuMind Enterprise Knowledge Platform")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign In" })).toHaveAttribute("href", "/login");
    expect(screen.getByRole("link", { name: "Create Organization" })).toHaveAttribute("href", "/register");
  });

  it("renders Button and Badge variants", () => {
    render(
      <div>
        <Button variant="outline">Save</Button>
        <Button loading>Saving</Button>
        <Badge variant="success">Published</Badge>
      </div>,
    );
    expect(screen.getByRole("button", { name: "Save" })).toBeInTheDocument();
    const loadingBtn = screen.getByRole("button", { name: "Saving" });
    expect(loadingBtn).toBeDisabled();
    expect(loadingBtn).toHaveAttribute("aria-busy", "true");
    expect(screen.getByText("Published")).toBeInTheDocument();
  });
});
