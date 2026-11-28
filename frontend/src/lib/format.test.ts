import { describe, expect, it } from "vitest";
import { compareDecimals, enumLabel, exitReasonLabel, formatDelta, formatIstDate, formatIstTime, formatMoney, formatPercent } from "./format";

describe("decimal string formatting", () => {
  it("groups large numbers without losing digits", () => {
    expect(formatMoney("900719925474099312345.995")).toBe("900,719,925,474,099,312,346.00");
    expect(formatMoney("-1234.505")).toBe("−1,234.51");
    expect(formatMoney("0")).toBe("0.00");
    expect(formatMoney("-0.001")).toBe("0.00");
    expect(formatMoney("1e-3")).toBe("0.00");
    expect(formatMoney("2.4e4")).toBe("24,000.00");
    expect(formatMoney("1.999", 0)).toBe("2");
  });
  it("uses signs and arrows for deltas, including rounded zero", () => {
    expect(formatDelta("1234.5")).toEqual({ text: "+1,234.50", arrow: "▲", tone: "up" });
    expect(formatDelta("-1234.5")).toEqual({ text: "−1,234.50", arrow: "▼", tone: "down" });
    expect(formatDelta("-0.004")).toEqual({ text: "0.00", arrow: "", tone: "neutral" });
    expect(formatDelta("9007199254740993").text).toBe("+9,007,199,254,740,993.00");
  });
  it("converts fraction strings to percent using decimal shifts", () => {
    expect(formatPercent("0.18")).toBe("18.00%");
    expect(formatPercent("-0.00555")).toBe("−0.56%");
    expect(formatPercent("0")).toBe("0.00%");
    expect(formatPercent("9007199254740993.12345")).toBe("900,719,925,474,099,312.35%");
  });
  it.each(["", "NaN", "Infinity", "1,000", "oops", "1e9999"])("rejects bad input %s", (value) => {
    expect(formatMoney(value)).toBe("--");
    expect(formatPercent(value)).toBe("--");
    expect(formatDelta(value)).toEqual({ text: "--", arrow: "", tone: "neutral" });
  });
  it("rejects invalid precision", () => {
    expect(formatMoney("10", -1)).toBe("--");
    expect(formatPercent("10", 21)).toBe("--");
  });
});

describe("IST formatting", () => {
  it("formats time and date across midnight in IST", () => {
    expect(formatIstTime("2026-11-27T18:45:01Z")).toBe("00:15:01");
    expect(formatIstDate("2026-11-27T18:45:01Z")).toBe("28 Nov 2026");
  });
  it("rejects bad timestamps", () => {
    expect(formatIstDate("bad")).toBe("--");
    expect(formatIstTime("")).toBe("--");
  });
});
describe("compareDecimals", () => {
  it("compares exactly, including values beyond double precision", () => {
    expect(compareDecimals("24000", "24000.000000")).toBe(0);
    expect(compareDecimals("9007199254740993", "9007199254740992")).toBe(1);
    expect(compareDecimals("-1.5", "-1.50001")).toBe(1);
    expect(compareDecimals("0", "-0.0")).toBe(0);
    expect(compareDecimals("1e2", "99.99")).toBe(1);
  });
  it("returns null for bad input", () => {
    expect(compareDecimals("abc", "1")).toBeNull();
    expect(compareDecimals("1", "")).toBeNull();
  });
});

describe("exit reason label", () => {
  it("starts the sentence with a capital and keeps the rest", () => {
    expect(exitReasonLabel("trailing stop hit")).toBe("Trailing stop hit");
    expect(exitReasonLabel("time exit")).toBe("Time exit");
    expect(exitReasonLabel("stop out: equity below the margin level")).toBe("Stop out: equity below the margin level");
  });

  it("shows a dash for an empty reason", () => {
    expect(exitReasonLabel("")).toBe("--");
    expect(exitReasonLabel("  ")).toBe("--");
    expect(exitReasonLabel(null)).toBe("--");
  });
});

describe("enum label", () => {
  it("turns backend enums into words", () => {
    expect(enumLabel("TOKEN_EXPIRED")).toBe("Token expired");
    expect(enumLabel("ENTER_LONG")).toBe("Enter long");
    expect(enumLabel("FILLED")).toBe("Filled");
    expect(enumLabel("")).toBe("--");
    expect(enumLabel(undefined)).toBe("--");
  });
});
