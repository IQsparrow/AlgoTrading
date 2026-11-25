import type { UTCTimestamp } from "lightweight-charts";
import { describe, expect, it } from "vitest";
import type { Bar } from "./candles";
import { nextBarFromIso, replayIntervalMs, stepBackBars } from "./replay";

const T0 = Date.UTC(2024, 0, 1) / 1000;

function bar(i: number): Bar {
  return {
    time: (T0 + i * 60) as UTCTimestamp,
    open: 1,
    high: 1,
    low: 1,
    close: 1,
    volume: 0,
  };
}

describe("stepBackBars", () => {
  it("drops the newest bar", () => {
    const bars = [bar(0), bar(1), bar(2)];
    expect(stepBackBars(bars)).toEqual([bar(0), bar(1)]);
  });

  it("keeps the last remaining bar", () => {
    expect(stepBackBars([bar(0)])).toEqual([bar(0)]);
  });

  it("returns an empty list unchanged", () => {
    expect(stepBackBars([])).toEqual([]);
  });
});

describe("nextBarFromIso", () => {
  it("returns the UTC instant one second after the given time", () => {
    expect(nextBarFromIso(T0)).toBe("2024-01-01T00:00:01.000Z");
  });

  it("advances by exactly one second so the next fetch never repeats the cursor bar", () => {
    const cursor = T0 + 3600;
    expect(new Date(nextBarFromIso(cursor)).getTime() / 1000).toBe(cursor + 1);
  });
});

describe("replayIntervalMs", () => {
  it("advances one bar per second at 1x", () => {
    expect(replayIntervalMs(1)).toBe(1000);
  });

  it("scales the delay inversely with speed", () => {
    expect(replayIntervalMs(0.25)).toBe(4000);
    expect(replayIntervalMs(10)).toBe(100);
  });
});
