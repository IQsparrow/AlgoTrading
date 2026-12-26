// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DrawingToolbar } from "./DrawingToolbar";

afterEach(cleanup);

describe("DrawingToolbar", () => {
  const base = {
    tool: "select" as const, count: 0, replay: false, stamp: "★", hidden: false, magnet: false, locked: false, keep: false, canUndo: false, canRedo: false,
    onTool: vi.fn(), onStamp: vi.fn(), onHidden: vi.fn(), onMagnet: vi.fn(), onLocked: vi.fn(), onKeep: vi.fn(), onUndo: vi.fn(), onRedo: vi.fn(), onClear: vi.fn(),
  };

  it("shows one button a group, marks the group in use, and opens its tools", () => {
    render(<DrawingToolbar {...base} tool="trend" />);
    for (const name of ["Select and move", "Line tools", "Fibonacci and Gann tools", "Pattern tools", "Position and range tools", "Brush and shapes", "Text and notes", "Symbols", "Measure", "Zoom in"]) {
      expect(screen.getByRole("button", { name })).toBeTruthy();
    }
    expect(screen.getByRole("button", { name: "Line tools" }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByRole("button", { name: "Position and range tools" }).getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(screen.getByRole("button", { name: "Line tools" }));
    for (const name of ["Trend line", "Ray", "Info line", "Extended line", "Trend angle", "Horizontal price line", "Horizontal ray", "Vertical time line", "Cross line", "Arrow", "Parallel channel", "Pitchfork"]) {
      expect(screen.getByRole("menuitemradio", { name })).toBeTruthy();
    }
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("picks Long and Short position from the position tools", () => {
    const onTool = vi.fn();
    render(<DrawingToolbar {...base} onTool={onTool} />);
    fireEvent.click(screen.getByRole("button", { name: "Position and range tools" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Long position" }));
    fireEvent.click(screen.getByRole("button", { name: "Position and range tools" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Short position" }));
    expect(onTool.mock.calls).toEqual([["long"], ["short"]]);
  });

  it("offers the shapes, the ranges, the fans and the notes", () => {
    const onTool = vi.fn();
    render(<DrawingToolbar {...base} onTool={onTool} />);
    const picks: [string, string][] = [
      ["Brush and shapes", "Circle"], ["Brush and shapes", "Ellipse"], ["Brush and shapes", "Triangle"], ["Brush and shapes", "Path"], ["Brush and shapes", "Highlighter"],
      ["Position and range tools", "Price range"], ["Position and range tools", "Date range"], ["Position and range tools", "Date and price range"],
      ["Fibonacci and Gann tools", "Fibonacci fan"], ["Fibonacci and Gann tools", "Fibonacci time zones"], ["Fibonacci and Gann tools", "Gann fan"],
      ["Text and notes", "Callout"], ["Text and notes", "Price label"],
    ];
    for (const [group, name] of picks) {
      fireEvent.click(screen.getByRole("button", { name: group }));
      fireEvent.click(screen.getByRole("menuitemradio", { name }));
    }
    expect(onTool.mock.calls.map(([tool]) => tool)).toEqual(
      ["circle", "ellipse", "triangle", "polyline", "highlighter", "pricerange", "daterange", "range", "fibfan", "fibtime", "gannfan", "callout", "pricelabel"],
    );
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

  it("offers undo and redo only when there is a step, and turns stay in drawing mode on", () => {
    const onUndo = vi.fn();
    const onRedo = vi.fn();
    const onKeep = vi.fn();
    const { rerender } = render(<DrawingToolbar {...base} onUndo={onUndo} onRedo={onRedo} onKeep={onKeep} />);
    expect((screen.getByRole("button", { name: "Undo" }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Redo" }) as HTMLButtonElement).disabled).toBe(true);
    rerender(<DrawingToolbar {...base} canUndo canRedo keep onUndo={onUndo} onRedo={onRedo} onKeep={onKeep} />);
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    fireEvent.click(screen.getByRole("button", { name: "Redo" }));
    expect(screen.getByRole("button", { name: "Stay in drawing mode" }).getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: "Stay in drawing mode" }));
    expect([onUndo.mock.calls.length, onRedo.mock.calls.length, onKeep.mock.calls.length]).toEqual([1, 1, 1]);
  });

  it("says how to use the tool, how many drawings there are, and the replay rule", () => {
    render(<DrawingToolbar {...base} tool="hline" count={2} replay />);
    const hint = screen.getByRole("status").textContent ?? "";
    expect(hint).toContain("Click the chart to place a horizontal price line.");
    expect(hint).toContain("2 drawings.");
    expect(hint).toContain("In replay, drawings stop at the cursor.");
  });
});
