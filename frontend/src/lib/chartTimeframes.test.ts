import { describe, expect, it } from "vitest";
import type { UTCTimestamp } from "lightweight-charts";
import {
  chartTimeframeLabel, chartTimeframeName, chartTimeframeSeconds, customTimeframe, DEFAULT_FAVOURITES, FAVOURITES_KEY,
  isChartTimeframe, isStoredTimeframe, loadFavourites, toggleFavourite,
} from "./chartTimeframes";
import { DEFAULT_STYLE, heikinAshi, isChartStyle, readChartStyle } from "./chartStyle";
import { loadChartLayout, CHART_LAYOUT_KEY, CHART_LAYOUT_VERSION } from "./chartLayout";

describe("chart timeframes", () => {
  it("accepts the grammar of the backend and nothing else", () => {
    for (const ok of ["1m", "25m", "125m", "375m", "60m", "1d", "1w", "1mo", "3mo", "12mo"]) expect(isChartTimeframe(ok)).toBe(true);
    for (const bad of ["0m", "376m", "1h", "1W", "2d", "2mo", "", 5, null]) expect(isChartTimeframe(bad)).toBe(false);
  });

  it("labels hours and calendar timeframes", () => {
    expect(["5m", "60m", "120m", "75m", "1d", "1w", "1mo"].map((c) => chartTimeframeLabel(c as never))).toEqual(["5m", "1H", "2H", "75m", "1D", "1W", "1M"]);
    expect(chartTimeframeName("240m")).toBe("4 hours");
    expect(chartTimeframeLabel("6mo")).toBe("6M");
    expect(chartTimeframeName("12mo")).toBe("12 months");
    expect(chartTimeframeName("1m")).toBe("1 minute");
    expect(chartTimeframeSeconds("125m")).toBe(7500);
  });

  it("knows which timeframes are stored", () => {
    expect(isStoredTimeframe("15m")).toBe(true);
    expect(isStoredTimeframe("25m")).toBe(false);
    expect(isStoredTimeframe("1w")).toBe(false);
  });

  it("turns a custom entry into a code or a clear error", () => {
    expect(customTimeframe("90", "minutes")).toEqual({ code: "90m" });
    expect(customTimeframe("6", "hours")).toEqual({ code: "360m" });
    expect(customTimeframe("7", "hours")).toEqual({ error: "Hours go from 1 to 6." });
    expect(customTimeframe("2.5", "minutes")).toEqual({ error: "Enter a whole number." });
  });

  it("loads favourites safely and never empties the quick row", () => {
    expect(loadFavourites({ getItem: () => "not json" })).toEqual(DEFAULT_FAVOURITES);
    expect(loadFavourites({ getItem: (k) => (k === FAVOURITES_KEY ? JSON.stringify(["1w", "bad", "25m"]) : null) })).toEqual(["25m", "1w"]);
    expect(toggleFavourite(["5m"], "5m")).toEqual(["5m"]);
    expect(toggleFavourite(["5m", "1d"], "75m")).toEqual(["5m", "75m", "1d"]);
  });
});

describe("chart style", () => {
  it("computes Heikin Ashi from real bars without keeping real price texts", () => {
    const t = (n: number) => n as UTCTimestamp;
    const bars = [
      { time: t(1), open: 100, high: 110, low: 90, close: 104, volume: 5, texts: { open: "100", high: "110", low: "90", close: "104" } },
      { time: t(2), open: 104, high: 108, low: 100, close: 106, volume: 7 },
    ];
    const [a, b] = heikinAshi(bars);
    expect(a).toMatchObject({ time: 1, open: 102, close: 101, high: 110, low: 90, volume: 5 });
    expect(a.texts).toBeUndefined();
    expect(b).toMatchObject({ open: 101.5, close: 104.5, high: 108, low: 100 });
  });

  it("validates a saved style and gives old layouts the default style", () => {
    expect(isChartStyle({ type: "area", scale: "percent", invert: true, volumeProfile: true })).toBe(true);
    expect(isChartStyle({ type: "renko", scale: "normal", invert: false, volumeProfile: false })).toBe(false);
    // A style saved before the volume profile existed keeps its values.
    expect(readChartStyle({ type: "area", scale: "log", invert: true })).toEqual({ type: "area", scale: "log", invert: true, volumeProfile: false });
    expect(readChartStyle({ type: "renko", scale: "log", invert: true })).toEqual(DEFAULT_STYLE);
    expect(readChartStyle(null)).toEqual(DEFAULT_STYLE);
    const saved = { version: CHART_LAYOUT_VERSION, layout: 1, active: 0, syncCrosshair: false, panes: [{ instrument: null, timeframe: "125m" }] };
    const { state } = loadChartLayout({ getItem: (k) => (k === CHART_LAYOUT_KEY ? JSON.stringify(saved) : null) });
    expect(state.panes[0]).toEqual({ instrument: null, timeframe: "125m", style: DEFAULT_STYLE });
  });
});
