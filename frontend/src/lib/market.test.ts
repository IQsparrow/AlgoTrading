import { describe, expect, it } from "vitest";
import type { Bar } from "./candles";
import {
  changePercent,
  formatAsOf,
  formatChange,
  instrumentsUrl,
  legendAt,
  sourceLabel,
  timeframeLabel,
} from "./market";

function bar(time: number, close: number, volume = 10): Bar {
  return {
    time: time as Bar["time"],
    open: close - 1,
    high: close + 1,
    low: close - 2,
    close,
    volume,
  };
}

describe("timeframeLabel", () => {
  it("shows 60m as 1H and 1d as 1D", () => {
    expect(timeframeLabel("60m")).toBe("1H");
    expect(timeframeLabel("1d")).toBe("1D");
    expect(timeframeLabel("5m")).toBe("5m");
  });
});

describe("changePercent", () => {
  it("computes percent versus the previous close", () => {
    expect(changePercent(110, 100)).toBeCloseTo(10);
    expect(changePercent(90, 100)).toBeCloseTo(-10);
  });

  it("returns null without a usable reference", () => {
    expect(changePercent(110, null)).toBeNull();
    expect(changePercent(110, undefined)).toBeNull();
    expect(changePercent(110, 0)).toBeNull();
  });
});

describe("formatChange", () => {
  it("signs positive values and handles null", () => {
    expect(formatChange(1.234)).toBe("+1.23%");
    expect(formatChange(-0.5)).toBe("-0.50%");
    expect(formatChange(null)).toBe("--");
  });
});

describe("instrumentsUrl", () => {
  it("builds the query with search text and segment filter", () => {
    expect(instrumentsUrl("  nifty ", "IDX")).toBe("/api/v1/instruments?limit=200&q=nifty&segment=IDX");
    expect(instrumentsUrl("", "ALL")).toBe("/api/v1/instruments?limit=200");
  });
});

describe("sourceLabel", () => {
  it("labels synthetic-only, mixed, real, and empty sources", () => {
    expect(sourceLabel(["synthetic"])).toEqual({ label: "SYNTHETIC", synthetic: true });
    expect(sourceLabel(["csv", "synthetic"])).toEqual({ label: "MIXED (SYNTHETIC)", synthetic: true });
    expect(sourceLabel(["csv"])).toEqual({ label: "CSV", synthetic: false });
    expect(sourceLabel([])).toEqual({ label: "NO DATA", synthetic: false });
  });
});

describe("formatAsOf", () => {
  it("renders an ISO instant in IST", () => {
    // 04:30 UTC is 10:00 IST
    const text = formatAsOf("2026-11-25T04:30:00+00:00");
    expect(text).toContain("10:00");
    expect(text).toContain("IST");
    expect(formatAsOf("not a date")).toBe("--");
  });
});

describe("legendAt", () => {
  const bars = [bar(100, 100), bar(200, 110), bar(300, 99)];

  it("defaults to the last bar", () => {
    const legend = legendAt(bars, null);
    expect(legend?.time).toBe(300);
    expect(legend?.changePct).toBeCloseTo(-10);
  });

  it("uses the bar at the given time and its previous close", () => {
    const legend = legendAt(bars, 200);
    expect(legend?.close).toBe(110);
    expect(legend?.changePct).toBeCloseTo(10);
  });

  it("has no change for the first bar and no legend for unknown times", () => {
    expect(legendAt(bars, 100)?.changePct).toBeNull();
    expect(legendAt(bars, 999)).toBeNull();
    expect(legendAt([], null)).toBeNull();
  });
});
