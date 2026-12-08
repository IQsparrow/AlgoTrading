import { describe, expect, it } from "vitest";
import type { Bar } from "./candles";
import { barChange, indexAtOrBefore, MAX_APPENDED_BARS, samePoints } from "./chartData";

const bar = (i: number, close = 100): Bar => ({ time: (1_700_000_000 + i * 60) as Bar["time"], open: 1, high: 2, low: 0, close, volume: 1 });
const run = (n: number) => Array.from({ length: n }, (_, i) => bar(i));

describe("barChange", () => {
  it("sees nothing to send when the bars are the same", () => {
    const bars = run(5);
    expect(barChange(bars, bars)).toEqual({ kind: "none" });
    expect(barChange(bars, [...bars])).toEqual({ kind: "none" });
  });

  it("sends only the last bar when it moved", () => {
    const bars = run(5);
    const next = [...bars.slice(0, 4), bar(4, 101)];
    expect(barChange(bars, next)).toEqual({ kind: "update", bars: [next[4]] });
  });

  it("sends the last bar and the new ones when bars were added at the end", () => {
    const bars = run(5);
    const next = [...bars, bar(5), bar(6)];
    expect(barChange(bars, next)).toEqual({ kind: "update", bars: next.slice(4) });
  });

  it("starts over when older bars arrive, bars go away, an older bar changes, or many bars arrive at once", () => {
    const bars = run(5);
    expect(barChange(bars, [bar(-1), ...bars])).toEqual({ kind: "reset" });
    expect(barChange(bars, bars.slice(0, 3))).toEqual({ kind: "reset" });
    expect(barChange(bars, [bars[0], bar(1, 50), ...bars.slice(2)])).toEqual({ kind: "reset" });
    expect(barChange(bars, [...bars, ...Array.from({ length: MAX_APPENDED_BARS + 1 }, (_, i) => bar(5 + i))])).toEqual({ kind: "reset" });
    expect(barChange([], bars)).toEqual({ kind: "reset" });
  });
});

describe("samePoints", () => {
  it("compares time, value and colour", () => {
    const a = [{ time: 1, value: 2 }, { time: 2, value: 3, color: "x" }];
    expect(samePoints(a, a.map((p) => ({ ...p })))).toBe(true);
    expect(samePoints(a, [a[0], { ...a[1], value: 4 }])).toBe(false);
    expect(samePoints(a, [a[0], { ...a[1], color: "y" }])).toBe(false);
    expect(samePoints(undefined, a)).toBe(false);
  });
});

describe("indexAtOrBefore", () => {
  it("finds the bar at or before a time", () => {
    const bars = run(10);
    expect(indexAtOrBefore(bars, bars[4].time as number)).toBe(4);
    expect(indexAtOrBefore(bars, (bars[4].time as number) + 30)).toBe(4);
    expect(indexAtOrBefore(bars, (bars[0].time as number) - 1)).toBe(-1);
    expect(indexAtOrBefore(bars, (bars[9].time as number) + 999)).toBe(9);
  });
});
