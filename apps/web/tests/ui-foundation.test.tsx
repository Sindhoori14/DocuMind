import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import HomePage from "@/app/page";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";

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
      </div>,
    );
    expect(screen.getByRole("button", { name: "Save" })).toBeInTheDocument();
    expect(screen.getByText("Published")).toBeInTheDocument();
  });

  it("renders Card with CardFooter", () => {
    render(
      <Card>
        <CardHeader>
          <CardTitle>Title</CardTitle>
        </CardHeader>
        <CardContent>Body</CardContent>
        <CardFooter>Footer Actions</CardFooter>
      </Card>,
    );
    expect(screen.getByText("Footer Actions")).toBeInTheDocument();
  });
});
