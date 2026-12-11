import { describe, expect, it } from "vitest";
import {
  formatAsOf,
  formatChange,
  instrumentsUrl,
  sourceLabel,
  timeframeLabel,
} from "./market";

describe("timeframeLabel", () => {
  it("shows 60m as 1H and 1d as 1D", () => {
    expect(timeframeLabel("60m")).toBe("1H");
    expect(timeframeLabel("1d")).toBe("1D");
    expect(timeframeLabel("5m")).toBe("5m");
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

