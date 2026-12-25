import { describe, expect, it, vi } from "vitest";
import type { SeriesAttachedParameter, Time } from "lightweight-charts";
import type { FlowMarks } from "../../lib/flowMarks";
import { FlowMarksPrimitive } from "./flowMarksPrimitive";

const marks: FlowMarks = {
  walls: [
    { side: "ASK", price: 110, from: 0, to: 60_000, weight: 1, label: "9" },
    { side: "BID", price: 90, from: 120_000, to: null, weight: 0.5, label: "40" },
    { side: "BID", price: 95, from: 120_000, to: null, weight: 1, label: "50" },
  ],
  gaps: [{ low: 98, high: 102, from: 60_000, to: null, way: "UP" }], breaks: [], swings: [], pairs: [], absorbed: [],
};

/** Bars are 10 px wide and price 100 is at y = 100; bar 0 has its middle at x = 50. */
function drawn(count: number) {
  const calls: unknown[][] = [];
  const context = new Proxy({} as Record<string, unknown>, {
    get: (own, name: string) => own[name] ?? ((...args: unknown[]) => { if (name === "measureText") return { width: 20 }; if (/fillRect|fillText/.test(name)) calls.push([name, ...args]); return undefined; }),
    set: (own, name: string, value) => { own[name] = value; return true; },
  });
  const primitive = new FlowMarksPrimitive({ up: "g", down: "r", muted: "m", text: "t", amber: "a" });
  const requestUpdate = vi.fn();
  primitive.attached({
    chart: { timeScale: () => ({ logicalToCoordinate: (n: number) => 50 + n * 10 }) }, series: { priceToCoordinate: (p: number) => 200 - p }, requestUpdate,
  } as unknown as SeriesAttachedParameter<Time>);
  primitive.setMarks(marks, 0, 60_000, count);
  for (const view of primitive.paneViews()) {
    view.renderer()?.draw({ useMediaCoordinateSpace: (run: (scope: unknown) => void) => run({ context, mediaSize: { width: 300, height: 200 } }) } as never);
  }
  return { calls, primitive, requestUpdate };
}

describe("FlowMarksPrimitive", () => {
  it("places walls by time and price, and names those that stand", () => {
    const { calls, requestUpdate } = drawn(10);
    expect(requestUpdate).toHaveBeenCalled();
    expect(calls).toEqual([
      ["fillRect", 55, 98, 90, 4], // the gap from bar 1 to the end of bar 9
      ["fillRect", 45, 86, 10, 8], // ended after one bar
      ["fillRect", 65, 107.5, 80, 5],
      ["fillRect", 65, 101, 80, 8],
      ["fillText", "50", 151, 105], // the label of 90 would cover it
    ]);
  });

  it("makes room for the nearest wall on each side, and draws nothing without bars", () => {
    expect(drawn(10).primitive.autoscaleInfo()).toEqual({ priceRange: { minValue: 95, maxValue: 95 } });
    expect(drawn(0).calls).toEqual([]);
  });
});
