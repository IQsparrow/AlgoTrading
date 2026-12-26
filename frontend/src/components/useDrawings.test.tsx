// @vitest-environment jsdom
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { Drawing } from "../lib/drawingsStore";
import { useDrawings } from "./useDrawings";

afterEach(() => {
  cleanup();
  window.localStorage.clear();
});

const line = (id: string, price: string): Drawing => ({ id, kind: "hline", price });

describe("useDrawings", () => {
  it("steps back and forward through the changes, and a new change ends redo", () => {
    const { result } = renderHook(() => useDrawings("k.undo", true));
    expect(result.current.toolbar).toMatchObject({ canUndo: false, canRedo: false });
    act(() => result.current.changeDrawings([line("a", "100")]));
    act(() => result.current.changeDrawings([line("a", "100"), line("b", "200")]));
    expect(result.current.toolbar).toMatchObject({ canUndo: true, canRedo: false, count: 2 });
    act(() => { expect(result.current.handleKey("undo")).toBe(true); });
    expect(result.current.drawings.map((d) => d.id)).toEqual(["a"]);
    act(() => { result.current.undo(); });
    expect(result.current.drawings).toEqual([]);
    expect(result.current.toolbar).toMatchObject({ canUndo: false, canRedo: true });
    act(() => { expect(result.current.handleKey("undo")).toBe(false); }); // nothing left: the key is not taken
    act(() => { result.current.redo(); });
    expect(result.current.drawings.map((d) => d.id)).toEqual(["a"]);
    act(() => result.current.changeDrawings([line("c", "300")]));
    expect(result.current.toolbar).toMatchObject({ canUndo: true, canRedo: false });
    // What is on the chart is what is saved.
    expect(JSON.parse(window.localStorage.getItem("k.undo") ?? "{}").drawings).toEqual([line("c", "300")]);
  });

  it("forgets the steps when the chart shows another instrument", () => {
    const { result, rerender } = renderHook(({ k }) => useDrawings(k, true), { initialProps: { k: "k.one" } });
    act(() => result.current.changeDrawings([line("a", "100")]));
    rerender({ k: "k.two" });
    expect(result.current.toolbar).toMatchObject({ canUndo: false, count: 0 });
  });

  it("keeps the tool picked after a drawing while stay in drawing mode is on, and Escape still drops it", () => {
    const { result } = renderHook(() => useDrawings("k.keep", true));
    act(() => result.current.toolbar.onTool("trend"));
    act(() => result.current.toolDone("select"));
    expect(result.current.tool).toBe("select"); // off: the pointer comes back
    act(() => result.current.toolbar.onKeep());
    act(() => result.current.toolbar.onTool("trend"));
    act(() => result.current.toolDone("select"));
    expect(result.current.tool).toBe("trend");
    act(() => result.current.toolbar.onTool("zoom"));
    act(() => result.current.toolDone("select"));
    expect(result.current.tool).toBe("select"); // zoom acts once
    act(() => result.current.toolbar.onTool("rect"));
    act(() => { result.current.handleKey("escape"); });
    expect(result.current.tool).toBe("select");
  });
});
