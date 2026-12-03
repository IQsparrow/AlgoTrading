import { describe, expect, it } from "vitest";
import type { Mt5TlbOverlay } from "../api/mt5";
import type { Bar } from "./candles";
import { chartHash, parseChartHash } from "./mt5Chart";
import { checkTlb, DEFAULT_TLB, decodeTlb, encodeTlb, loadTlb, tlbLines, tlbMarkers } from "./mt5Tlb";

const bars = [1000, 1060, 1120].map((time) => ({ time, open: 1, high: 2, low: 0, close: 1 }) as Bar);
const params = { swing_length: 5, retest_bars: 20, direction: "both" as const, stop_buffer_ticks: 0, risk_reward: "2", max_bars_in_trade: 0 };
const ev = (epoch: number, marker: Mt5TlbOverlay["markers"][number]["marker"], side: "long" | "short") => ({
  time: "", epoch, kind: "break" as const, side, price: "1", stop: null, target: null, reason: "", marker,
});
const overlay = (over: Partial<Mt5TlbOverlay>): Mt5TlbOverlay => ({
  model: "trendline_breaker", symbol: "X", timeframe: "M1", price: "bid", params, bars: 3, first: null, last: null, hash: "h", segments: [], markers: [], events: [],
  now: { resistance: null, support: null }, ...over,
});

describe("Trendline Breaker overlay helpers", () => {
  it("checks the settings", () => {
    expect(checkTlb(params)).toBeNull();
    expect(checkTlb({ ...params, swing_length: 0 })).toMatch(/Swing length/);
    expect(checkTlb({ ...params, swing_length: 2.5 })).toMatch(/Swing length/);
    expect(checkTlb({ ...params, retest_bars: 5000 })).toMatch(/Retest/);
    expect(checkTlb({ ...params, risk_reward: "-1" })).toMatch(/Risk/);
    expect(checkTlb({ ...params, risk_reward: "abc" })).toMatch(/Risk/);
    expect(checkTlb({ ...params, direction: "up" as never })).toMatch(/Direction/);
  });

  it("round-trips the settings through a chart address and refuses a bad one", () => {
    expect(decodeTlb(encodeTlb({ ...params, swing_length: 3, direction: "short" }))).toEqual({ ...params, swing_length: 3, direction: "short", on: true });
    expect(decodeTlb("0,20,both,0,2,0")).toBeNull();
    expect(decodeTlb(null)).toBeNull();
    const hash = chartHash({ connection: "c", symbol: "XAUUSD.m", timeframe: "M1", tlb: "5,20,both,0,2,0" });
    expect(parseChartHash(hash)?.tlb).toBe("5,20,both,0,2,0");
    expect(parseChartHash(chartHash({ connection: "c", symbol: "S", timeframe: "M1" }))?.tlb).toBeUndefined();
  });

  it("loads saved settings, and the default when they are broken", () => {
    const store = (value: string | null) => ({ getItem: () => value });
    expect(loadTlb(store(null), "k")).toEqual(DEFAULT_TLB);
    expect(loadTlb(store("not json"), "k")).toEqual(DEFAULT_TLB);
    expect(loadTlb(store(JSON.stringify({ ...params, swing_length: 0, on: true })), "k")).toEqual(DEFAULT_TLB);
    expect(loadTlb(store(JSON.stringify({ ...params, swing_length: 7, on: true })), "k").swing_length).toBe(7);
  });

  it("draws a line as two points, dashed when the server says so, and skips lines outside the bars", () => {
    const lines = tlbLines(overlay({
      segments: [
        { side: "long", from_epoch: 900, from_price: "10", to_epoch: 1060, to_price: "11", broken: true, dashed: true, ended: "used" },
        { side: "short", from_epoch: 1000, from_price: "5", to_epoch: 1120, to_price: "6", broken: false, dashed: false, ended: "open" },
        { side: "short", from_epoch: 10, from_price: "5", to_epoch: 20, to_price: "6", broken: false, dashed: false, ended: "dropped" },
      ],
    }), bars);
    expect(lines.map((l) => l.dashed)).toEqual([true, false]);
    expect(lines[0].data).toEqual([{ time: 900, value: 10 }, { time: 1060, value: 11 }]);
    expect(tlbLines(null, bars)).toEqual([]);
  });

  it("shows markers only on bars that are on screen, so a replay never shows a later one", () => {
    const marks = tlbMarkers(overlay({ markers: [ev(1060, "B", "long"), ev(1120, "SL", "short"), ev(5000, "TP", "long"), ev(1000, "CLOSE", "long"), ev(1000, null, "long")] }), bars);
    expect(marks.map((m) => m.text)).toEqual(["CLOSE", "B", "SL"]);
    expect(marks.find((m) => m.text === "SL")).toMatchObject({ position: "aboveBar", color: "#ef5350" });
  });
});
