import { describe, expect, it } from "vitest";
import {
  ageText, groupCounts, hoursTodayIst, istUtcText, MAX_WATCH, midText, plainNumber, quoteStatus, spreadPoints, sumText, toggleWatch, toneOf,
} from "./mt5Market";

describe("spread and mid price (exact, no float)", () => {
  it("counts the spread in points", () => {
    expect(spreadPoints("3661.57", "3661.83", "0.01")).toBe("26");
    expect(spreadPoints("1.08012", "1.08020", "0.00001")).toBe("8");
    expect(spreadPoints("160.814", "160.830", "0.001")).toBe("16");
    expect(spreadPoints("1.0", "1.0", "0.1")).toBe("0");
    expect(spreadPoints(null, "1.1", "0.1")).toBeNull();
    expect(spreadPoints("a", "1.1", "0.1")).toBeNull();
    expect(spreadPoints("1.0", "1.1", "0")).toBeNull();
  });

  it("builds the mid price as an exact decimal", () => {
    expect(midText("1.08012", "1.08020")).toBe("1.080160");
    expect(midText("3661.57", "3661.83")).toBe("3661.700");
    expect(midText("1", "2")).toBe("1.5");
    expect(midText("x", "2")).toBeNull();
  });
});

describe("quote age", () => {
  it("is none before a price, live up to 10 seconds, stale after", () => {
    expect(quoteStatus(null)).toBe("none");
    expect(quoteStatus(0)).toBe("live");
    expect(quoteStatus(10_000)).toBe("live");
    expect(quoteStatus(10_001)).toBe("stale");
  });

  it("reads as milliseconds, seconds or minutes", () => {
    expect(ageText(null)).toBe("--");
    expect(ageText(250)).toBe("250 ms");
    expect(ageText(12_400)).toBe("12 s");
    expect(ageText(300_000)).toBe("5 min");
  });
});

describe("watch list limit", () => {
  const full = Array.from({ length: MAX_WATCH }, (_, i) => `S${i}`);

  it("adds and removes, and refuses a 31st symbol with a clear message", () => {
    expect(toggleWatch(["A"], "B")).toEqual({ next: ["A", "B"], error: null });
    expect(toggleWatch(["A", "B"], "A")).toEqual({ next: ["B"], error: null });
    const refused = toggleWatch(full, "NEW");
    expect(refused.next).toEqual(full);
    expect(refused.error).toContain("30");
    expect(toggleWatch(full, "S3").next).toHaveLength(MAX_WATCH - 1);
  });
});

describe("groups and hours", () => {
  it("counts symbols per group, sorted by name", () => {
    expect(groupCounts([{ group: "Metals" }, { group: "Forex" }, { group: "Forex" }])).toEqual([
      { group: "Forex", count: 2 }, { group: "Metals", count: 1 },
    ]);
  });

  const closed: Record<"mon" | "tue" | "wed" | "thu" | "fri" | "sat" | "sun", [string, string][]> = { mon: [], tue: [], wed: [], thu: [], fri: [], sat: [], sun: [] };
  const wednesday = new Date(Date.UTC(2026, 11, 2, 12, 0)); // 17:30 IST on Wednesday 2 December

  it("shows today's hours in IST from the broker's UTC sessions", () => {
    expect(hoursTodayIst({ ...closed, wed: [["02:00", "12:00"]] }, wednesday)).toBe("07:30-17:30");
    expect(hoursTodayIst(closed, wednesday)).toBe("Closed today");
    expect(hoursTodayIst({ ...closed, tue: [["00:00", "24:00"]], wed: [["00:00", "24:00"]] }, wednesday)).toBe("All day");
  });

  it("joins the part of the UTC day before that falls in the IST morning", () => {
    expect(hoursTodayIst({ ...closed, tue: [["20:00", "24:00"]], wed: [["00:00", "02:00"]] }, wednesday)).toBe("01:30-07:30");
  });
});

describe("plain numbers and sums", () => {
  it("drops trailing zeros without float", () => {
    expect(plainNumber("100000.00000000")).toBe("100000");
    expect(plainNumber("0.01000000")).toBe("0.01");
    expect(plainNumber("-6.50")).toBe("-6.5");
    expect(plainNumber("100")).toBe("100");
    expect(plainNumber("n/a")).toBe("n/a");
  });

  it("adds decimal strings exactly and reads a tone", () => {
    expect(sumText(["10.50", "-3.25", "0.1"])).toBe("7.35");
    expect(sumText(["1", "x"])).toBeNull();
    expect(toneOf("-0.01")).toBe("down");
    expect(toneOf("0.00")).toBe("neutral");
    expect(toneOf("2")).toBe("up");
  });
});

describe("times", () => {
  it("shows IST with the UTC time for a hover", () => {
    const t = istUtcText(Date.UTC(2026, 11, 2, 19, 30));
    expect(t.ist).toContain("01:00:00");
    expect(t.ist.endsWith("IST")).toBe(true);
    expect(t.utc).toContain("19:30:00");
    expect(t.utc.endsWith("UTC")).toBe(true);
    expect(t.iso).toBe("2026-12-02T19:30:00.000Z");
    expect(istUtcText(Number.NaN).ist).toBe("--");
  });
});
