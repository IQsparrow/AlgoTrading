// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DrawingToolbar } from "./DrawingToolbar";

afterEach(cleanup);

describe("DrawingToolbar", () => {
  const base = { tool: "select" as const, hasSelection: false, count: 0, replay: false, onTool: vi.fn(), onDelete: vi.fn() };

  it("offers the four tools and select, marks the active one, and picks another", () => {
    const onTool = vi.fn();
    render(<DrawingToolbar {...base} tool="trend" onTool={onTool} />);
    for (const name of ["Select and move", "Horizontal price line", "Trend line", "Vertical time line", "Rectangle"]) expect(screen.getByRole("button", { name })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Trend line" }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByRole("button", { name: "Rectangle" }).getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(screen.getByRole("button", { name: "Rectangle" }));
    expect(onTool).toHaveBeenCalledWith("rect");
  });

  it("enables Delete only with a selection and calls it", () => {
    const onDelete = vi.fn();
    const { rerender } = render(<DrawingToolbar {...base} onDelete={onDelete} />);
    expect((screen.getByRole("button", { name: "Delete selected drawing" }) as HTMLButtonElement).disabled).toBe(true);
    rerender(<DrawingToolbar {...base} hasSelection onDelete={onDelete} />);
    fireEvent.click(screen.getByRole("button", { name: "Delete selected drawing" }));
    expect(onDelete).toHaveBeenCalledOnce();
  });

  it("says how to use the tool, how many drawings there are, and the replay rule", () => {
    render(<DrawingToolbar {...base} tool="hline" count={2} replay />);
    const hint = screen.getByRole("status").textContent ?? "";
    expect(hint).toContain("Click the chart to place a horizontal price line.");
    expect(hint).toContain("2 drawings.");
    expect(hint).toContain("In replay, drawings stop at the cursor.");
  });
});
