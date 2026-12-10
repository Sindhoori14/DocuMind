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
        <Badge variant="success">Published</Badge>
        <Badge variant="outline">Draft</Badge>
      </div>,
    );
    expect(screen.getByRole("button", { name: "Save" })).toBeInTheDocument();
    expect(screen.getByText("Published")).toBeInTheDocument();
    expect(screen.getByText("Draft")).toHaveClass("border-slate-300");
  });
});
