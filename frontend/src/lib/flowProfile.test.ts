import { describe, expect, it } from "vitest";
import type { FlowIndicatorBar, FlowProfile } from "../api/orderflowFeed";
import { away, drawnProfile, movedRange, timesOnScreen, toIstField } from "./flowProfile";

const T = Date.parse("2026-12-25T10:00:00Z");
const bars = (first: number, count: number) => Array.from({ length: count }, (_, i) => ({ time: new Date(T + (first + i) * 60_000).toISOString() }) as FlowIndicatorBar);

describe("drawnProfile", () => {
  it("finds the POC and the value area among rows with an empty price between them", () => {
    const rows = [["100.00", "1", "0"], ["100.10", "2", "2"], ["100.40", "5", "4"], ["100.50", "1", "2"]].map(([price, buy, sell]) => ({ price, buy, sell }));
    const found = drawnProfile({ row: "0.10", rows, poc: "100.40", val: "100.10", vah: "100.49", volume: "17" } as FlowProfile);
    expect(found).toMatchObject({ poc: 2, valueLow: 1, valueHigh: 2, total: 17 });
    expect(found?.rows[2]).toEqual({ low: 100.4, high: 100.5, volume: 9 });
    expect(drawnProfile({ rows: [] } as unknown as FlowProfile)).toBeNull();
  });
});

describe("movedRange", () => {
  it("goes along with new bars at the newest one", () => {
    expect(movedRange({ from: 80, to: 113 }, bars(0, 100), bars(0, 103), 60_000)).toEqual({ from: 83, to: 116 });
  });
  it("keeps the times on screen when older bars were dropped at the front", () => {
    expect(movedRange({ from: 20, to: 50 }, bars(0, 100), bars(2, 100), 60_000)).toEqual({ from: 18, to: 48 });
  });
  it("follows a replay that jumped back", () => {
    expect(movedRange({ from: 80, to: 113 }, bars(0, 100), bars(0, 40), 60_000)).toEqual({ from: 20, to: 53 });
  });
});

it("gives the times on screen, open at the newest bar", () => {
  expect(timesOnScreen({ from: 1.2, to: 3.9 }, bars(0, 10), 60_000)).toEqual({ from: "2026-12-25T10:02:00.000Z", to: "2026-12-25T10:04:00.000Z" });
  expect(timesOnScreen({ from: -5, to: 20 }, bars(0, 10), 60_000)).toEqual({ from: "2026-12-25T10:00:00.000Z", to: null });
  expect(timesOnScreen({ from: 12, to: 20 }, bars(0, 10), 60_000)).toBeNull();
});

it("writes Indian field times and distances", () => {
  expect(toIstField(T)).toBe("2026-12-25T15:30");
  expect([away("101.00", "100.50", 2), away("100.40", "100.50", 2), away("100.50", "100.50", 2), away(null, "1", 2)]).toEqual(["0.50 above the last price", "0.10 below the last price", "at the last price", ""]);
});
