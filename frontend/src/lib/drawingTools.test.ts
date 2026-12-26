import { describe, expect, it } from "vitest";
import type { Bar } from "./candles";
import { FAN_RATIOS, GANN_ANGLES, handlesOf, hitTest, marksOf, reshape, screenAngle, translateShape, type Mark, type PointShape } from "./drawingGeometry";
import { duplicateDrawing, isDrawing, MAX_POLYLINE_POINTS, type Drawing, type PointDrawing } from "./drawingsStore";
import { dateRangeLabel, fibLevels, legRatios, measureLabel, positionLabels, positionOutcome, priceRangeLabel, spanText, TOOL_GROUPS, TOOL_INFO } from "./drawingTools";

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

  it("accepts the new kinds with their point counts, and a path of 2 up to its limit", () => {
    const at = (n: number) => Array.from({ length: n }, (_, i) => ({ time: i * 60, price: "100.5" }));
    expect(isDrawing({ id: "a", kind: "circle", points: at(2) })).toBe(true);
    expect(isDrawing({ id: "a", kind: "circle", points: at(3) })).toBe(false);
    expect(isDrawing({ id: "a", kind: "pitchfork", points: at(3) })).toBe(true);
    expect(isDrawing({ id: "a", kind: "cross", points: at(1) })).toBe(true);
    expect(isDrawing({ id: "a", kind: "polyline", points: at(1) })).toBe(false);
    expect(isDrawing({ id: "a", kind: "polyline", points: at(MAX_POLYLINE_POINTS) })).toBe(true);
    expect(isDrawing({ id: "a", kind: "polyline", points: at(MAX_POLYLINE_POINTS + 1) })).toBe(false);
    expect(isDrawing({ id: "a", kind: "callout", points: at(2) })).toBe(false); // a callout needs its words
    expect(isDrawing({ id: "a", kind: "callout", points: at(2), text: "note" })).toBe(true);
  });

  it("keeps a look made of known values and refuses any other", () => {
    const line = { id: "a", kind: "hline", price: "100" };
    expect(isDrawing({ ...line, style: { color: "up", width: 3, dash: "dotted" } })).toBe(true);
    expect(isDrawing({ ...line, style: {} })).toBe(true);
    expect(isDrawing({ ...line, style: { color: "#ff0000" } })).toBe(false);
    expect(isDrawing({ ...line, style: { width: 9 } })).toBe(false);
    expect(isDrawing({ ...line, style: "bold" })).toBe(false);
  });

  it("copies a drawing a little later and lower, with its look and words and a new id", () => {
    const note: Drawing = { id: "a", kind: "callout", points: [{ time: 600, price: "200.00" }, { time: 900, price: "210.00" }], text: "note", style: { color: "down" } };
    const twin = duplicateDrawing(note, 60) as PointDrawing;
    expect(twin.id).not.toBe("a");
    expect(twin).toMatchObject({ kind: "callout", text: "note", style: { color: "down" } });
    expect(twin.points.map((p) => p.time)).toEqual([780, 1080]);
    expect(twin.points.map((p) => p.price)).toEqual(["199.60", "209.58"]);
    expect(duplicateDrawing({ id: "h", kind: "hline", price: "1.08500" }, 60)).toMatchObject({ kind: "hline", price: "1.08283" });
    expect(isDrawing(twin)).toBe(true);
  });
});

describe("the shapes of the newer tools", () => {
  const lines = (marks: Mark[]) => marks.filter((m): m is Extract<Mark, { type: "line" }> => m.type === "line");
  const texts = (marks: Mark[]) => marks.flatMap((m) => (m.type === "text" ? [m.text] : []));

  it("draws a pitchfork as a median through the middle of the swing and two lines beside it", () => {
    const fork: PointShape = { kind: "pitchfork", pts: [{ x: 100, y: 200 }, { x: 200, y: 100 }, { x: 200, y: 300 }] };
    const [median, swing, upper, lower] = lines(marksOf(fork, bounds));
    expect([median.x1, median.y1, median.y2]).toEqual([100, 200, 200]); // through (200, 200), the middle of the swing
    expect([swing.x1, swing.y1, swing.x2, swing.y2]).toEqual([200, 100, 200, 300]);
    expect([upper.y1, upper.y2, lower.y1, lower.y2]).toEqual([100, 100, 300, 300]); // both run level, like the median
    expect(lines(marksOf({ kind: "pitchfork", pts: [{ x: 1, y: 1 }, { x: 9, y: 9 }] }, bounds))).toHaveLength(1);
  });

  it("fans out one line a Fibonacci ratio and one a Gann angle, the 1/1 through the second point", () => {
    const fan = marksOf({ kind: "fibfan", pts: [{ x: 100, y: 300 }, { x: 300, y: 100 }] }, bounds);
    expect(texts(fan)).toEqual(FAN_RATIOS.map(String));
    expect(hitTest({ kind: "fibfan", pts: [{ x: 100, y: 300 }, { x: 300, y: 100 }] }, { x: 300, y: 200 }, 2, bounds)).toBe(true); // the 0.5 line
    const gann: PointShape = { kind: "gannfan", pts: [{ x: 100, y: 300 }, { x: 200, y: 200 }] };
    expect(texts(marksOf(gann, bounds))).toEqual(GANN_ANGLES.map(([name]) => name));
    expect(hitTest(gann, { x: 300, y: 100 }, 2, bounds)).toBe(true); // 1/1 runs on through (200, 200)
    expect(hitTest(gann, { x: 300, y: 200 }, 2, bounds)).toBe(true); // 1/2 rises half as fast
  });

  it("repeats a span of time at Fibonacci counts, inside the chart only", () => {
    const marks = marksOf({ kind: "fibtime", pts: [{ x: 100, y: 50 }, { x: 150, y: 50 }] }, bounds);
    expect(lines(marks).map((l) => l.x1)).toEqual([100, 150, 200, 250, 350, 500, 750]);
    expect(texts(marks)).toEqual(["0", "1", "2", "3", "5", "8", "13"]);
  });

  it("hits a circle and an ellipse inside or on the edge, and not beside them", () => {
    const circle: PointShape = { kind: "circle", pts: [{ x: 200, y: 200 }, { x: 250, y: 200 }] };
    expect(hitTest(circle, { x: 200, y: 245 }, 6, bounds)).toBe(true);
    expect(hitTest(circle, { x: 200, y: 262 }, 6, bounds)).toBe(false);
    const ellipse: PointShape = { kind: "ellipse", pts: [{ x: 100, y: 100 }, { x: 300, y: 200 }] };
    expect(marksOf(ellipse, bounds)).toEqual([{ type: "ellipse", cx: 200, cy: 150, rx: 100, ry: 50 }]);
    expect(hitTest(ellipse, { x: 110, y: 105 }, 6, bounds)).toBe(false); // the corner of its box is outside it
    expect(handlesOf(circle)).toHaveLength(2);
    expect(handlesOf({ kind: "highlighter", pts: [{ x: 1, y: 1 }, { x: 5, y: 5 }] })).toEqual([]);
  });

  it("closes a triangle, leaves a path open, and gives an arrow a head at its end", () => {
    const corners = [{ x: 10, y: 10 }, { x: 60, y: 10 }, { x: 60, y: 60 }];
    expect(marksOf({ kind: "triangle", pts: corners }, bounds)).toEqual([{ type: "path", points: corners, closed: true }]);
    expect(marksOf({ kind: "polyline", pts: corners }, bounds)).toEqual([{ type: "path", points: corners }]);
    const [shaft, head] = marksOf({ kind: "arrow", pts: [{ x: 0, y: 0 }, { x: 100, y: 0 }] }, bounds);
    expect(shaft).toMatchObject({ type: "line", x2: 100, y2: 0 });
    expect(head).toMatchObject({ type: "path", closed: true, solid: true });
    expect(head.type === "path" && head.points[0]).toEqual({ x: 100, y: 0 });
  });

  it("reads the angle of a line on the screen, up and to the right as positive", () => {
    expect(screenAngle({ x: 0, y: 100 }, { x: 100, y: 0 })).toBeCloseTo(45);
    expect(screenAngle({ x: 0, y: 0 }, { x: 100, y: 100 })).toBeCloseTo(-45);
    expect(texts(marksOf({ kind: "angle", pts: [{ x: 0, y: 100 }, { x: 100, y: 0 }] }, bounds))).toEqual(["45.0°"]);
  });

  it("writes a price range, a date range and both, and boxes a callout's words", () => {
    const a = { time: 0, price: "100.00" };
    const b = { time: 7200, price: "110.00" };
    const hour = [bar(0, 1, 1, 1), bar(3600, 1, 1, 1), bar(7200, 1, 1, 1)];
    expect(priceRangeLabel(a, b)).toBe("+10.00 (+10.00%)");
    expect(dateRangeLabel(a, b, hour)).toBe("2 bars · 2h");
    expect(measureLabel(a, b, hour)).toBe("+10.00 (+10.00%) · 2 bars · 2h");
    const up = marksOf({ kind: "pricerange", pts: [{ x: 10, y: 200 }, { x: 60, y: 100 }], labels: ["+10.00 (+10.00%)"] }, bounds);
    expect(up[0]).toMatchObject({ type: "rect", tone: "up", x: 10, y: 100, width: 50, height: 100 });
    expect(texts(up)).toEqual(["+10.00 (+10.00%)"]);
    expect(marksOf({ kind: "daterange", pts: [{ x: 10, y: 200 }, { x: 60, y: 100 }], labels: ["2 bars · 2h"] }, bounds)[0]).toMatchObject({ type: "rect", tone: "plain" });
    const callout = marksOf({ kind: "callout", pts: [{ x: 100, y: 100 }, { x: 200, y: 50 }], text: "note" }, bounds);
    expect(callout.some((m) => m.type === "rect" && m.box === true && m.x === 200)).toBe(true);
    expect(texts(callout)).toEqual(["note"]);
    expect(texts(marksOf({ kind: "pricelabel", pts: [{ x: 100, y: 100 }], labels: ["23317.50"] }, bounds))).toEqual(["23317.50"]);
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
