// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DrawingToolbar } from "./DrawingToolbar";

afterEach(cleanup);

describe("DrawingToolbar", () => {
  const base = {
    tool: "select" as const, hasSelection: false, count: 0, replay: false, stamp: "★", hidden: false, magnet: false, locked: false,
    onTool: vi.fn(), onStamp: vi.fn(), onHidden: vi.fn(), onMagnet: vi.fn(), onLocked: vi.fn(), onDelete: vi.fn(), onClear: vi.fn(),
  };

  it("shows one button a group, marks the group in use, and opens its tools", () => {
    render(<DrawingToolbar {...base} tool="trend" />);
    for (const name of ["Select and move", "Line tools", "Fibonacci tools", "Pattern tools", "Position tools", "Brush and shapes", "Text", "Symbols", "Measure", "Zoom in"]) {
      expect(screen.getByRole("button", { name })).toBeTruthy();
    }
    expect(screen.getByRole("button", { name: "Line tools" }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByRole("button", { name: "Position tools" }).getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(screen.getByRole("button", { name: "Line tools" }));
    for (const name of ["Trend line", "Ray", "Extended line", "Horizontal price line", "Horizontal ray", "Vertical time line", "Parallel channel"]) {
      expect(screen.getByRole("menuitemradio", { name })).toBeTruthy();
    }
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("picks Long and Short position from the position tools", () => {
    const onTool = vi.fn();
    render(<DrawingToolbar {...base} onTool={onTool} />);
    fireEvent.click(screen.getByRole("button", { name: "Position tools" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Long position" }));
    fireEvent.click(screen.getByRole("button", { name: "Position tools" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Short position" }));
    expect(onTool.mock.calls).toEqual([["long"], ["short"]]);
  });

  it("places the chosen symbol, hides drawings and removes them all only after a yes", () => {
    const onTool = vi.fn();
    const onStamp = vi.fn();
    const onHidden = vi.fn();
    const onClear = vi.fn();
    const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
    render(<DrawingToolbar {...base} count={2} onTool={onTool} onStamp={onStamp} onHidden={onHidden} onClear={onClear} />);
    fireEvent.click(screen.getByRole("button", { name: "Symbols" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Symbol 🚀" }));
    expect(onStamp).toHaveBeenCalledWith("🚀");
    expect(onTool).toHaveBeenCalledWith("stamp");
    fireEvent.click(screen.getByRole("button", { name: "Hide drawings" }));
    expect(onHidden).toHaveBeenCalledOnce();
    fireEvent.click(screen.getByRole("button", { name: "Remove all drawings" }));
    expect(onClear).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Remove all drawings" }));
    expect(onClear).toHaveBeenCalledOnce();
    confirm.mockRestore();
  });

  it("turns the magnet and the lock on and off", () => {
    const onMagnet = vi.fn();
    const onLocked = vi.fn();
    render(<DrawingToolbar {...base} locked onMagnet={onMagnet} onLocked={onLocked} />);
    expect(screen.getByRole("button", { name: "Lock drawings" }).getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: "Magnet" }));
    fireEvent.click(screen.getByRole("button", { name: "Lock drawings" }));
    expect([onMagnet.mock.calls.length, onLocked.mock.calls.length]).toEqual([1, 1]);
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
