import { describe, expect, it, vi } from "vitest";
import type { CandleRow } from "../api/types";
import {
  needsScrollToNewest,
  atBarCap,
  type Bar,
  formatAxisTime,
  formatIst,
  istDateEndIso,
  istDateStartIso,
  isIntraday,
  MAX_SERIES_BARS,
  mergeBars,
  toBars,
  toUtcSeconds,
} from "./candles";

function row(ts: string, close = "100.000000"): CandleRow {
  return [ts, "99.500000", "101.000000", "99.000000", close, "1000", null, []];
}

describe("toUtcSeconds", () => {
  it("converts an IST-offset instant to UTC epoch seconds", () => {
    // IST midnight on 24 Nov 2025 is 18:30 UTC on 23 Nov.
    expect(toUtcSeconds("2025-11-24T00:00:00+05:30")).toBe(Date.UTC(2025, 10, 23, 18, 30) / 1000);
  });

  it("rejects invalid timestamps", () => {
    expect(() => toUtcSeconds("not-a-time")).toThrow();
  });
});

describe("toBars", () => {
  it("parses prices, sorts ascending, and keeps the last row for a duplicate time", () => {
    const bars = toBars([
      row("2025-11-25T00:00:00+05:30", "2.000000"),
      row("2025-11-24T00:00:00+05:30", "1.000000"),
      row("2025-11-24T00:00:00+05:30", "9.000000"),
    ]);

    expect(bars).toHaveLength(2);
    expect(bars[0].time).toBe(toUtcSeconds("2025-11-24T00:00:00+05:30"));
    expect(bars[0].close).toBe(9);
    expect(bars[0].volume).toBe(1000);
    expect(bars[1].close).toBe(2);
  });
});

describe("mergeBars", () => {
  it("unions by time, sorts, and lets incoming bars replace overlaps", () => {
    const [d23, d24, d25] = toBars([
      row("2025-11-23T00:00:00+05:30", "1.000000"),
      row("2025-11-24T00:00:00+05:30", "2.000000"),
      row("2025-11-25T00:00:00+05:30", "3.000000"),
    ]);
    const replaced = { ...d24, close: 20 };

    const merged = mergeBars([d24, d25], [d23, replaced]);

    expect(merged.map((b) => b.time)).toEqual([d23.time, d24.time, d25.time]);
    expect(merged[1].close).toBe(20);
  });
});

describe("IST date helpers", () => {
  it("builds offset-aware start and end of an IST day", () => {
    expect(istDateStartIso("2025-11-24")).toBe("2025-11-24T00:00:00+05:30");
    expect(istDateEndIso("2025-11-24")).toBe("2025-11-24T23:59:59+05:30");
  });

  it("treats only non-daily timeframes as intraday", () => {
    expect(isIntraday("1d")).toBe(false);
    expect(isIntraday("15m")).toBe(true);
  });
});

describe("IST formatting", () => {
  it("shows the IST wall clock for an intraday bar (03:45 UTC is 09:15 IST)", () => {
    const time = toUtcSeconds("2025-11-24T03:45:00Z");
    const label = formatIst(time, true);

    expect(label).toContain("09:15");
    expect(label).toContain("Nov");
    expect(label).toContain("IST");
  });

  it("shows only the date for a daily bar", () => {
    const time = toUtcSeconds("2025-11-24T00:00:00+05:30");
    const label = formatIst(time, false);

    expect(label).toContain("24");
    expect(label).toContain("2025");
    expect(label).not.toMatch(/\d{2}:\d{2}/);
  });

  it("formats axis ticks in IST", () => {
    const time = toUtcSeconds("2025-11-24T03:45:00Z");
    expect(formatAxisTime(time, true)).toBe("09:15");
  });
});

describe("mergeBars on long series", () => {
  const at = (i: number) => ({ time: 1_700_000_000 + i * 60, open: 1, high: 2, low: 0, close: 1, volume: 1 }) as Bar;
  const run = (from: number, n: number) => Array.from({ length: n }, (_, k) => at(from + k));

  it("appends and prepends in order without sorting the whole series", () => {
    const existing = run(100, 1000);
    const sort = vi.spyOn(Array.prototype, "sort");
    const merged = mergeBars(mergeBars(existing, run(1100, 5)), run(90, 10));
    expect(sort).not.toHaveBeenCalled();
    sort.mockRestore();
    expect(merged).toHaveLength(1015);
    expect(merged.every((b, k) => k === 0 || b.time > merged[k - 1].time)).toBe(true);
  });

  it("replaces bars it already has instead of doubling them", () => {
    const merged = mergeBars(run(0, 10), [{ ...at(9), close: 7 }, at(10)]);
    expect(merged).toHaveLength(11);
    expect(merged[9].close).toBe(7);
  });

  it("keeps at most the cap, dropping the oldest, and says when the cap is reached", () => {
    const merged = mergeBars(run(0, 8), run(8, 4), 10);
    expect(merged).toHaveLength(10);
    expect(merged[0].time).toBe(at(2).time);
    expect(atBarCap(merged, 10)).toBe(true);
    expect(atBarCap(run(0, 9), 10)).toBe(false);
    expect(MAX_SERIES_BARS).toBe(50_000);
  });
});

describe("needsScrollToNewest", () => {
  it("keeps the room to the right of the newest bar, and moves when that bar has left the view", () => {
    expect(needsScrollToNewest({ from: 20, to: 120 }, 99)).toBe(false); // newest visible, room beside it
    expect(needsScrollToNewest({ from: 0, to: 98.5 }, 99)).toBe(true); // a new bar past the right edge
    expect(needsScrollToNewest({ from: 90, to: 190 }, 99)).toBe(true); // mostly empty space: back to the bars
    expect(needsScrollToNewest(null, 99)).toBe(true);
  });
});
