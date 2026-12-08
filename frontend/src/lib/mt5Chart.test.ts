import { describe, expect, it } from "vitest";
import type { Mt5CandleRow } from "../api/mt5";
import type { Bar } from "./candles";
import {
  barStart, candlesToBars, chartHash, chartHref, closedOnly, DEFAULT_LAYOUT, drawingScope, isoSeconds, layoutKey, loadLayout, parseChartHash, saveLayout, updateForming,
} from "./mt5Chart";

const row = (time: string, close = "1.10000"): Mt5CandleRow => ({ time, open: "1.09900", high: "1.10100", low: "1.09800", close, volume: "120", spread: "0.00020" });
const sec = (iso: string) => Date.parse(iso) / 1000;

describe("bar times", () => {
  it("finds the start of the bar on the broker's clock", () => {
    const t = sec("2026-12-02T19:30:00Z");
    expect(barStart(t, "H1", 7200)).toBe(sec("2026-12-02T19:00:00Z"));
    expect(barStart(t, "M5", 7200)).toBe(sec("2026-12-02T19:30:00Z"));
    // H4 bars open at 20:00 broker time, which is 18:00 UTC at +2 hours
    expect(barStart(t, "H4", 7200)).toBe(sec("2026-12-02T18:00:00Z"));
    // daily bars open at broker midnight, 22:00 UTC the day before
    expect(barStart(t, "D1", 7200)).toBe(sec("2026-12-01T22:00:00Z"));
  });

  it("writes UTC seconds as an ISO string with a Z", () => {
    expect(isoSeconds(sec("2026-12-02T19:30:05Z"))).toBe("2026-12-02T19:30:05Z");
  });
});

describe("candles to bars", () => {
  it("sorts, drops repeats and keeps the API's own price text", () => {
    const bars = candlesToBars({ items: [row("2026-12-02T11:00:00+00:00", "1.1"), row("2026-12-02T10:00:00+00:00"), row("2026-12-02T11:00:00+00:00", "1.20000")] });
    expect(bars.map((b) => b.time)).toEqual([sec("2026-12-02T10:00:00Z"), sec("2026-12-02T11:00:00Z")]);
    expect(bars[1].close).toBe(1.2);
    expect(bars[1].texts).toEqual({ open: "1.09900", high: "1.10100", low: "1.09800", close: "1.20000" });
    expect(bars[1].forming).toBeUndefined();
  });

  it("keeps only bars whose period has passed", () => {
    const bars = candlesToBars({ items: [row("2026-12-02T17:00:00Z"), row("2026-12-02T18:00:00Z")] });
    const now = sec("2026-12-02T18:59:59Z");
    expect(closedOnly(bars, "H1", now).map((b) => b.time)).toEqual([sec("2026-12-02T17:00:00Z")]);
    expect(closedOnly(bars, "H1", now + 1)).toHaveLength(2);
    expect(closedOnly([{ ...bars[0], forming: true }], "H1", now)).toEqual([]);
  });
});

describe("the forming candle", () => {
  const closed: Bar = candlesToBars({ items: [row("2026-12-02T18:00:00Z", "1.10000")] })[0];
  const at = (iso: string) => Date.parse(iso);

  it("opens at the previous close, is flagged forming and follows the mid price", () => {
    const first = updateForming(null, "H1", "1.10040", "1.10060", at("2026-12-02T19:05:00Z"), closed, 7200);
    expect(first).not.toBeNull();
    expect(first?.forming).toBe(true);
    expect(first?.time).toBe(sec("2026-12-02T19:00:00Z"));
    expect(first?.open).toBe(1.1);
    expect(first?.close).toBe(1.1005);
    const next = updateForming(first, "H1", "1.09900", "1.09920", at("2026-12-02T19:20:00Z"), closed, 7200);
    expect(next?.high).toBe(1.1005);
    expect(next?.low).toBe(1.0991);
    expect(next?.close).toBe(1.0991);
    expect(next?.forming).toBe(true);
  });

  it("starts again at the first price when no closed bar is just before it, and for a new period", () => {
    const gap = updateForming(null, "H1", "1.20000", "1.20020", at("2026-12-02T21:10:00Z"), closed, 7200);
    expect(gap?.open).toBe(1.2001);
    const fresh = updateForming(gap, "H1", "1.21000", "1.21020", at("2026-12-02T22:00:01Z"), closed, 7200);
    expect(fresh?.time).toBe(sec("2026-12-02T22:00:00Z"));
    expect(fresh?.open).toBe(1.2101);
  });

  it("refuses a price that is not a decimal", () => {
    expect(updateForming(null, "H1", "x", "1.1", at("2026-12-02T19:05:00Z"), closed, 7200)).toBeNull();
  });
});

describe("the chart's address", () => {
  it("round-trips connection, symbol and timeframe, even for odd broker names", () => {
    for (const symbol of ["XAUUSD.m", "#US500", "BTC/USD", "EURUSD+"]) {
      const hash = chartHash({ connection: "c1", symbol, timeframe: "M15" });
      expect(parseChartHash(hash)).toEqual({ connection: "c1", symbol, timeframe: "M15" });
    }
    expect(chartHref({ connection: "c1", symbol: "XAUUSD.m", timeframe: "H4" }, "http://127.0.0.1:5173")).toBe("http://127.0.0.1:5173/#/mt5/chart?c=c1&s=XAUUSD.m&tf=H4");
  });

  it("reads a missing or bad timeframe as not given, and refuses other hashes", () => {
    expect(parseChartHash("#/mt5/chart?c=c1&s=EURUSD.m")).toEqual({ connection: "c1", symbol: "EURUSD.m", timeframe: null });
    expect(parseChartHash("#/mt5/chart?c=c1&s=EURUSD.m&tf=W1")?.timeframe).toBeNull();
    expect(parseChartHash("#/mt5/chart?s=EURUSD.m")).toBeNull();
    expect(parseChartHash("#/ui-preview")).toBeNull();
    expect(parseChartHash("")).toBeNull();
  });
});

describe("saved layout", () => {
  const store = () => {
    const data = new Map<string, string>();
    return { getItem: (k: string) => data.get(k) ?? null, setItem: (k: string, v: string) => void data.set(k, v), data };
  };

  it("is kept per user and connection and comes back as saved", () => {
    const s = store();
    const layout = {
      ...DEFAULT_LAYOUT, timeframe: "M5" as const, indicators: [{ id: "EMA-1", name: "EMA" as const, params: { period: 9 }, visible: false }], accountOpen: true, watchOpen: false,
      count: 4 as const, active: 2, syncCrosshair: true,
      panes: [{ symbol: "XAUUSD.m", timeframe: "M5" as const }, { symbol: "EURUSD.m", timeframe: "M15" as const }, { symbol: "", timeframe: "H4" as const }, { symbol: "US30", timeframe: "D1" as const }],
    };
    expect(saveLayout(s, layoutKey("u1", "c1"), layout)).toBe(true);
    expect(loadLayout(s, layoutKey("u1", "c1"))).toEqual(layout);
    expect(loadLayout(s, layoutKey("u2", "c1"))).toEqual(DEFAULT_LAYOUT);
    expect(loadLayout(s, layoutKey("u1", "c2"))).toEqual(DEFAULT_LAYOUT);
    expect(layoutKey("u1", "c1")).not.toBe(layoutKey("u2", "c1"));
    expect(drawingScope("u1", "c1", "XAUUSD.m")).not.toBe(drawingScope("u2", "c1", "XAUUSD.m"));
  });

  it("reads a layout saved before several charts existed as one chart on its timeframe", () => {
    const s = store();
    const key = layoutKey("u1", "c1");
    s.data.set(key, JSON.stringify({ version: 1, timeframe: "M15", indicators: [], accountOpen: false, watchOpen: true }));
    const read = loadLayout(s, key);
    expect(read.count).toBe(1);
    expect(read.active).toBe(0);
    expect(read.syncCrosshair).toBe(false);
    expect(read.panes[0]).toEqual({ symbol: "", timeframe: "M15" });
    expect(read.panes).toHaveLength(4);
  });

  it("reads broken, foreign or old data as the default and drops a bad indicator", () => {
    const s = store();
    const key = layoutKey("u1", "c1");
    s.data.set(key, "{not json");
    expect(loadLayout(s, key)).toEqual(DEFAULT_LAYOUT);
    s.data.set(key, JSON.stringify({ version: 99, timeframe: "M5" }));
    expect(loadLayout(s, key)).toEqual(DEFAULT_LAYOUT);
    s.data.set(key, JSON.stringify({
      version: 1, timeframe: "nope",
      indicators: [{ id: "a", name: "EMA", params: { period: 5 }, visible: true }, { id: "b", name: "EVIL", params: {}, visible: true }, { id: "c", name: "RSI", params: { period: "x" }, visible: true }],
    }));
    const loaded = loadLayout(s, key);
    expect(loaded.timeframe).toBe(DEFAULT_LAYOUT.timeframe);
    expect(loaded.indicators.map((i) => i.id)).toEqual(["a"]);
  });

  it("does not hold a pairing token", () => {
    const s = store();
    saveLayout(s, layoutKey("u1", "c1"), DEFAULT_LAYOUT);
    expect(JSON.stringify([...s.data])).not.toMatch(/token/i);
  });
});
