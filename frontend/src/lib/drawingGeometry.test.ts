import { describe, expect, it } from "vitest";
import {
  barStepSeconds, clamp, clampPoint, distanceToSegment, hitTest, logicalToTime, normalizeRect, pickShape, priceString, timeToLogical, toPrimitive, translateShape,
  type Bounds, type Shape,
} from "./drawingGeometry";

const bounds: Bounds = { width: 400, height: 200 };

describe("hit testing", () => {
  it("hits a horizontal and a vertical line within the tolerance only", () => {
    expect(hitTest({ kind: "hline", y: 100 }, { x: 5, y: 105 })).toBe(true);
    expect(hitTest({ kind: "hline", y: 100 }, { x: 5, y: 107 })).toBe(false);
    expect(hitTest({ kind: "vline", x: 50 }, { x: 44, y: 3 })).toBe(true);
    expect(hitTest({ kind: "vline", x: 50 }, { x: 43, y: 3 })).toBe(false);
  });

  it("measures distance to a segment, including past its ends", () => {
    expect(distanceToSegment({ x: 5, y: 3 }, { x: 0, y: 0 }, { x: 10, y: 0 })).toBe(3);
    expect(distanceToSegment({ x: 13, y: 4 }, { x: 0, y: 0 }, { x: 10, y: 0 })).toBe(5);
    expect(distanceToSegment({ x: 3, y: 4 }, { x: 0, y: 0 }, { x: 0, y: 0 })).toBe(5);
  });

  it("hits a trend line near the segment, not near its extension", () => {
    const trend: Shape = { kind: "trend", a: { x: 0, y: 0 }, b: { x: 100, y: 100 } };
    expect(hitTest(trend, { x: 50, y: 53 })).toBe(true);
    expect(hitTest(trend, { x: 50, y: 70 })).toBe(false);
    expect(hitTest(trend, { x: 130, y: 130 })).toBe(false);
  });

  it("hits a rectangle inside or at its edge, whichever corner order it was drawn in", () => {
    const rect: Shape = { kind: "rect", a: { x: 100, y: 80 }, b: { x: 20, y: 20 } };
    expect(hitTest(rect, { x: 60, y: 50 })).toBe(true);
    expect(hitTest(rect, { x: 104, y: 84 })).toBe(true);
    expect(hitTest(rect, { x: 110, y: 50 })).toBe(false);
  });

  it("picks the topmost shape when several overlap", () => {
    const items = [{ id: "under", shape: { kind: "hline", y: 100 } as Shape }, { id: "over", shape: { kind: "hline", y: 102 } as Shape }];
    expect(pickShape(items, { x: 0, y: 101 })?.id).toBe("over");
    expect(pickShape(items, { x: 0, y: 150 })).toBeNull();
    expect(pickShape([], { x: 0, y: 0 })).toBeNull();
  });
});

describe("clamp and move", () => {
  it("clamps numbers and points into the bounds", () => {
    expect(clamp(5, 0, 3)).toBe(3);
    expect(clamp(-1, 0, 3)).toBe(0);
    expect(clampPoint({ x: -10, y: 500 }, bounds)).toEqual({ x: 0, y: 200 });
    expect(clampPoint({ x: 10, y: 20 }, bounds)).toEqual({ x: 10, y: 20 });
  });

  it("moves a line along its own axis only", () => {
    expect(translateShape({ kind: "hline", y: 50 }, 99, 20, bounds)).toEqual({ kind: "hline", y: 70 });
    expect(translateShape({ kind: "vline", x: 50 }, 30, 99, bounds)).toEqual({ kind: "vline", x: 80 });
  });

  it("moves a trend line or rectangle without changing its size", () => {
    const rect: Shape = { kind: "rect", a: { x: 10, y: 10 }, b: { x: 60, y: 40 } };
    expect(translateShape(rect, 25, 5, bounds)).toEqual({ kind: "rect", a: { x: 35, y: 15 }, b: { x: 85, y: 45 } });
  });

  it("stops a move where the shape would leave the chart, keeping its shape", () => {
    const trend: Shape = { kind: "trend", a: { x: 300, y: 150 }, b: { x: 380, y: 190 } };
    expect(translateShape(trend, 500, 500, bounds)).toEqual({ kind: "trend", a: { x: 320, y: 160 }, b: { x: 400, y: 200 } });
    expect(translateShape(trend, -999, -999, bounds)).toEqual({ kind: "trend", a: { x: 0, y: 0 }, b: { x: 80, y: 40 } });
    expect(translateShape({ kind: "hline", y: 190 }, 0, 50, bounds)).toEqual({ kind: "hline", y: 200 });
  });
});

describe("what is painted, and the replay cut-off", () => {
  it("normalises a rectangle drawn right to left", () => {
    expect(normalizeRect({ x: 90, y: 70 }, { x: 10, y: 20 })).toEqual({ x: 10, y: 20, width: 80, height: 50 });
  });

  it("draws everything fully when there is no cursor", () => {
    expect(toPrimitive({ kind: "hline", y: 50 }, bounds)).toEqual({ type: "line", x1: 0, y1: 50, x2: 400, y2: 50 });
    expect(toPrimitive({ kind: "vline", x: 120 }, bounds)).toEqual({ type: "line", x1: 120, y1: 0, x2: 120, y2: 200 });
  });

  it("stops a horizontal line at the cursor and hides a vertical line to its right", () => {
    expect(toPrimitive({ kind: "hline", y: 50 }, bounds, 150)).toEqual({ type: "line", x1: 0, y1: 50, x2: 150, y2: 50 });
    expect(toPrimitive({ kind: "vline", x: 120 }, bounds, 150)).not.toBeNull();
    expect(toPrimitive({ kind: "vline", x: 151 }, bounds, 150)).toBeNull();
  });

  it("cuts a trend line at the cursor on the line itself, whichever end was drawn first", () => {
    const forward = toPrimitive({ kind: "trend", a: { x: 100, y: 100 }, b: { x: 300, y: 0 } }, bounds, 200);
    expect(forward).toEqual({ type: "line", x1: 100, y1: 100, x2: 200, y2: 50 });
    const backward = toPrimitive({ kind: "trend", a: { x: 300, y: 0 }, b: { x: 100, y: 100 } }, bounds, 200);
    expect(backward).toEqual(forward);
    expect(toPrimitive({ kind: "trend", a: { x: 250, y: 0 }, b: { x: 300, y: 10 } }, bounds, 200)).toBeNull();
    expect(toPrimitive({ kind: "trend", a: { x: 10, y: 0 }, b: { x: 100, y: 10 } }, bounds, 200)).toEqual({ type: "line", x1: 10, y1: 0, x2: 100, y2: 10 });
  });

  it("cuts a rectangle at the cursor and hides one that starts after it", () => {
    expect(toPrimitive({ kind: "rect", a: { x: 100, y: 20 }, b: { x: 300, y: 80 } }, bounds, 180)).toEqual({ type: "rect", x: 100, y: 20, width: 80, height: 60 });
    expect(toPrimitive({ kind: "rect", a: { x: 190, y: 20 }, b: { x: 300, y: 80 } }, bounds, 180)).toBeNull();
    expect(toPrimitive({ kind: "rect", a: { x: 100, y: 20 }, b: { x: 150, y: 80 } }, bounds, 180)).toEqual({ type: "rect", x: 100, y: 20, width: 50, height: 60 });
  });
});

describe("time and price conversion", () => {
  const times = [1000, 1060, 1120, 1180];

  it("maps a time to a logical index, inside, between and beyond the bars", () => {
    expect(timeToLogical(times, 1060, 60)).toBe(1);
    expect(timeToLogical(times, 1090, 60)).toBe(1.5);
    expect(timeToLogical(times, 1180, 60)).toBe(3);
    expect(timeToLogical(times, 1300, 60)).toBe(5);
    expect(timeToLogical(times, 940, 60)).toBe(-1);
    expect(timeToLogical([], 5, 60)).toBe(0);
  });

  it("maps back, and a round trip returns the same second", () => {
    for (const t of [940, 1000, 1030, 1119, 1180, 1300]) {
      expect(logicalToTime(times, timeToLogical(times, t, 60), 60)).toBe(t);
    }
    expect(logicalToTime([], 3, 60)).toBe(0);
  });

  it("copes with a session gap between bars", () => {
    const gap = [1000, 1060, 90000];
    expect(timeToLogical(gap, 45500, 60)).toBeCloseTo(1.5, 1);
  });

  it("takes the bar step from the newest two bars, with a fallback", () => {
    expect(barStepSeconds(times)).toBe(60);
    expect(barStepSeconds([5])).toBe(60);
    expect(barStepSeconds([5, 5], 30)).toBe(30);
  });

  it("writes a chart price as a string of 2 to 4 decimals", () => {
    expect(priceString(24000.5)).toBe("24000.50");
    expect(priceString(100)).toBe("100.00");
    expect(priceString(1.234567)).toBe("1.23457"); // a currency pair keeps its fifth decimal
    expect(priceString(0.1 + 0.2)).toBe("0.30");
    expect(priceString(-5.1)).toBe("-5.10");
  });
});
