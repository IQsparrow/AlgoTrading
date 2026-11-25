import { describe, expect, it } from "vitest";
import {
  IV_SOURCE_NOTE,
  costModelFor,
  costRows,
  epochSeconds,
  equitySeries,
  formatMetric,
  istRange,
  ivNote,
  resultMatch,
} from "./backtest";

describe("ivNote", () => {
  it("states the assumed IV only for the F&O cost model", () => {
    expect(ivNote("in_fno_v1")).toBe(IV_SOURCE_NOTE);
    expect(IV_SOURCE_NOTE).toContain("iv_source: assumed");
    expect(ivNote("in_equity_intraday_v1")).toBeNull();
  });
});

describe("istRange", () => {
  it("maps inclusive IST dates to aware session bounds", () => {
    expect(istRange("2025-11-24", "2025-12-05")).toEqual({
      ok: true,
      from_ts: "2025-11-24T00:00:00+05:30",
      to_ts: "2025-12-05T23:59:59+05:30",
    });
  });

  it("accepts a single-day range", () => {
    const r = istRange("2025-11-24", "2025-11-24");
    expect(r.ok).toBe(true);
  });

  it("rejects malformed dates", () => {
    expect(istRange("24/11/2025", "2025-12-05")).toEqual({
      ok: false,
      error: "Enter both dates as YYYY-MM-DD",
    });
  });

  it("rejects a month that does not exist", () => {
    expect(istRange("2025-13-01", "2025-12-05")).toEqual({
      ok: false,
      error: "Enter valid calendar dates",
    });
  });

  it("rejects a from date after the to date", () => {
    expect(istRange("2025-12-06", "2025-12-05")).toEqual({
      ok: false,
      error: "From date must not be after To date",
    });
  });
});

describe("equity helpers", () => {
  it("converts ISO timestamps to epoch seconds", () => {
    expect(epochSeconds("2025-11-24T03:45:00+00:00")).toBe(1763955900);
  });

  it("builds chart points from the equity curve, in order", () => {
    const points = equitySeries([
      { ts: "2025-11-24T03:45:00+00:00", equity: "100000.00" },
      { ts: "2025-11-24T03:50:00+00:00", equity: "100020.50" },
    ]);
    expect(points).toEqual([
      { time: 1763955900, value: 100000 },
      { time: 1763956200, value: 100020.5 },
    ]);
  });
});

describe("costRows", () => {
  it("lists components in fixed order with the total last", () => {
    const rows = costRows({
      total: "52.22",
      gst: "4.15",
      stt: "25.00",
      brokerage: "20.00",
      exchange_txn: "2.97",
      sebi_fee: "0.10",
      stamp_duty: "0.00",
    });
    expect(rows.map((r) => r.key)).toEqual([
      "brokerage",
      "stt",
      "exchange_txn",
      "sebi_fee",
      "stamp_duty",
      "gst",
      "total",
    ]);
    expect(rows[0]).toEqual({ key: "brokerage", label: "Brokerage", value: "20.00" });
    expect(rows[rows.length - 1]).toEqual({ key: "total", label: "Total", value: "52.22" });
  });

  it("skips components that are absent", () => {
    expect(costRows({ total: "0.00" })).toEqual([{ key: "total", label: "Total", value: "0.00" }]);
  });
});

describe("formatMetric", () => {
  it("shows n/a for null, undefined, and empty values", () => {
    expect(formatMetric(null)).toBe("n/a");
    expect(formatMetric(undefined)).toBe("n/a");
    expect(formatMetric("")).toBe("n/a");
  });

  it("passes strings and numbers through unchanged", () => {
    expect(formatMetric("-1234.50")).toBe("-1234.50");
    expect(formatMetric(7)).toBe("7");
  });
});

describe("resultMatch", () => {
  it("returns null when there is no previous run to compare", () => {
    expect(resultMatch(null, "abc")).toBeNull();
  });

  it("reports identical hashes on rerun", () => {
    expect(resultMatch("abc", "abc")).toBe("IDENTICAL");
  });

  it("reports differing hashes", () => {
    expect(resultMatch("abc", "def")).toBe("DIFFERENT");
  });
});

describe("costModelFor", () => {
  it("uses the equity model for plain equity runs", () => {
    expect(costModelFor({ contractMode: "specific", segment: "EQ", hasOption: false })).toBe("in_equity_intraday_v1");
  });

  it("uses the F&O model for futures, options, and continuous runs", () => {
    expect(costModelFor({ contractMode: "specific", segment: "FUT", hasOption: false })).toBe("in_fno_v1");
    expect(costModelFor({ contractMode: "specific", segment: "OPT", hasOption: false })).toBe("in_fno_v1");
    expect(costModelFor({ contractMode: "continuous", segment: "FUT", hasOption: false })).toBe("in_fno_v1");
  });

  it("uses the F&O model when an option selector drives an index underlying", () => {
    expect(costModelFor({ contractMode: "specific", segment: "IDX", hasOption: true })).toBe("in_fno_v1");
  });
});
