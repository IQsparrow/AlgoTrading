import { describe, expect, it } from "vitest";
import type { Bar } from "./candles";
import { handlesOf, hitTest, marksOf, reshape, translateShape, type PointShape } from "./drawingGeometry";
import { isDrawing, type PointDrawing } from "./drawingsStore";
import { fibLevels, legRatios, measureLabel, positionLabels, positionOutcome, spanText, TOOL_GROUPS, TOOL_INFO } from "./drawingTools";

const bounds = { width: 800, height: 400 };
const bar = (time: number, high: number, low: number, close: number) => ({ time, open: close, high, low, close }) as unknown as Bar;
const position = (kind: "long" | "short", target: string, stop: string): PointDrawing => ({
  id: "p", kind, points: [{ time: 100, price: "100.00" }, { time: 400, price: target }, { time: 400, price: stop }],
});

describe("the tool list", () => {
  it("puts every tool in exactly one group", () => {
    const listed = TOOL_GROUPS.flatMap((group) => group.tools).sort();
    expect(listed).toEqual(Object.keys(TOOL_INFO).sort());
  });
});

describe("stored point drawings", () => {
  it("accepts the right number of points and refuses anything else", () => {
    expect(isDrawing(position("long", "110.00", "95.00"))).toBe(true);
    expect(isDrawing({ id: "a", kind: "long", points: [{ time: 1, price: "1" }] })).toBe(false);
    expect(isDrawing({ id: "a", kind: "text", points: [{ time: 1, price: "1" }] })).toBe(false);
    expect(isDrawing({ id: "a", kind: "text", points: [{ time: 1, price: "1" }], text: "note" })).toBe(true);
    expect(isDrawing({ id: "a", kind: "brush", points: [{ time: 1, price: "1" }] })).toBe(false);
    expect(isDrawing({ id: "a", kind: "measure", points: [] })).toBe(false);
  });
});

describe("Long and Short position", () => {
  it("writes reward, risk and the ratio from the three prices", () => {
    expect(positionLabels(position("long", "110.00", "95.00"), [])).toEqual([
      "Long 100.00 · R:R 2.00 · not started",
      "Target 110.00 · +10.00 (+10.00%)",
      "Stop 95.00 · −5.00 (−5.00%)",
    ]);
    expect(positionLabels(position("short", "90.00", "105.00"), [])[0]).toBe("Short 100.00 · R:R 2.00 · not started");
  });

  it("says what later bars did: stop, target or still open, and the stop wins a bar that touched both", () => {
    const long = position("long", "110.00", "95.00");
    expect(positionOutcome(long, [bar(100, 200, 1, 100), bar(160, 104, 99, 103)])).toBe("open +3.00"); // the entry bar itself is not read
    expect(positionOutcome(long, [bar(160, 111, 99, 110)])).toBe("target hit");
    expect(positionOutcome(long, [bar(160, 101, 94, 96)])).toBe("stop hit");
    expect(positionOutcome(long, [bar(160, 120, 90, 100)])).toBe("stop hit");
    const short = position("short", "90.00", "105.00");
    expect(positionOutcome(short, [bar(160, 101, 89, 90)])).toBe("target hit");
    expect(positionOutcome(short, [bar(160, 103, 98, 102)])).toBe("open −2.00");
  });

  it("is a green box to the target and a red box to the stop, reshaped by its dots", () => {
    const shape: PointShape = { kind: "long", pts: [{ x: 100, y: 200 }, { x: 260, y: 100 }, { x: 260, y: 250 }], labels: ["e", "t", "s"] };
    const boxes = marksOf(shape, bounds).filter((m) => m.type === "rect");
    expect(boxes).toEqual([
      { type: "rect", x: 100, y: 100, width: 160, height: 100, tone: "up" },
      { type: "rect", x: 100, y: 200, width: 160, height: 50, tone: "down" },
    ]);
    expect(handlesOf(shape)).toHaveLength(4);
    // The target cannot be dragged under the entry, nor the stop over it.
    expect((reshape(shape, 1, { x: 0, y: 300 }) as PointShape).pts[1]).toEqual({ x: 260, y: 198 });
    expect((reshape(shape, 2, { x: 0, y: 50 }) as PointShape).pts[2]).toEqual({ x: 260, y: 202 });
    expect((reshape(shape, 3, { x: 400, y: 0 }) as PointShape).pts.map((p) => p.x)).toEqual([100, 400, 400]);
    expect(hitTest(shape, { x: 150, y: 120 }, 6, bounds)).toBe(true);
    expect(hitTest(shape, { x: 600, y: 120 }, 6, bounds)).toBe(false);
  });
});

describe("other tools", () => {
  it("runs a ray on one way and an extended line both ways", () => {
    const pts = [{ x: 100, y: 100 }, { x: 200, y: 100 }];
    expect(hitTest({ kind: "ray", pts }, { x: 700, y: 100 }, 6, bounds)).toBe(true);
    expect(hitTest({ kind: "ray", pts }, { x: 10, y: 100 }, 6, bounds)).toBe(false);
    expect(hitTest({ kind: "extended", pts }, { x: 10, y: 100 }, 6, bounds)).toBe(true);
  });

  it("gives Fibonacci levels from the two or three prices", () => {
    const fib: PointDrawing = { id: "f", kind: "fib", points: [{ time: 1, price: "100.00" }, { time: 2, price: "200.00" }] };
    expect(fibLevels(fib).map((l) => l.price)).toEqual(["200.00", "176.40", "161.80", "150.00", "138.20", "121.40", "100.00"]);
    const ext: PointDrawing = { id: "e", kind: "fibext", points: [{ time: 1, price: "100.00" }, { time: 2, price: "120.00" }, { time: 3, price: "110.00" }] };
    expect(fibLevels(ext).find((l) => l.label.startsWith("1 "))?.price).toBe("130.00");
  });

  it("reads a measurement and the legs of a pattern", () => {
    const bars = [bar(60, 1, 1, 1), bar(120, 1, 1, 1), bar(180, 1, 1, 1)];
    expect(measureLabel({ time: 60, price: "100.00" }, { time: 180, price: "101.00" }, bars)).toBe("+1.00 (+1.00%) · 2 bars · 2m");
    expect(spanText(90061)).toBe("1d 1h");
    expect(legRatios([{ time: 1, price: "100" }, { time: 2, price: "110" }, { time: 3, price: "105" }])).toEqual(["0.500"]);
  });

  it("moves a point drawing freely, past the edges too", () => {
    const moved = translateShape({ kind: "xabcd", pts: [{ x: 790, y: 10 }] }, 50, 5, bounds) as PointShape;
    expect(moved.pts).toEqual([{ x: 840, y: 15 }]);
  });
});
