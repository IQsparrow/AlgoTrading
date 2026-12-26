import { describe, expect, it } from "vitest";
import {
  IV_SOURCE_NOTE,
  costModelFor,
  exitsByReason,
  rateBadges,
  costRows,
  epochSeconds,
  equitySeries,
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

describe("exitsByReason", () => {
  const trade = (exit_reason: string, pnl: string) => ({ exit_reason, pnl });
  it("groups by reason, counts them and sums P&L exactly, biggest group first", () => {
    const rows = exitsByReason([
      trade("stop hit", "-100.10"),
      trade("trailing stop hit", "50.05"),
      trade("stop hit", "-0.01"),
      trade("time exit", "9007199254740993.10"),
      trade("trailing stop hit", "0.05"),
      trade("stop hit", "0"),
    ]);
    expect(rows).toEqual([
      { reason: "stop hit", count: 3, pnl: "-100.11" },
      { reason: "trailing stop hit", count: 2, pnl: "50.10" },
      { reason: "time exit", count: 1, pnl: "9007199254740993.10" },
    ]);
  });
  it("keeps the new exit reasons and handles no trades", () => {
    expect(exitsByReason([])).toEqual([]);
    expect(exitsByReason([trade("time exit", "1")]).map((r) => r.reason)).toEqual(["time exit"]);
  });
});

describe("rateBadges", () => {
  it("reports the built-in rates and the review status of an F&O run", () => {
    expect(rateBadges({ model_id: "in_fno_v1", rates_status: "RATES_TO_REVIEW" })).toEqual({
      costModel: "in_fno_v1", rateSet: "Built-in rates", status: "RATES_TO_REVIEW",
    });
  });
  it("names an owner rate set and a reviewed status", () => {
    expect(rateBadges({ model_id: "in_fno_v1", rate_set: "v3 April 2026", rates_status: "REVIEWED" })).toEqual({
      costModel: "in_fno_v1", rateSet: "v3 April 2026", status: "REVIEWED",
    });
  });
  it("treats the equity model, which has no status, as rates to review", () => {
    expect(rateBadges({ model_id: "in_equity_intraday_v1" }).status).toBe("RATES_TO_REVIEW");
    expect(rateBadges({}).costModel).toBe("unknown");
  });
});

describe("tradesOptions", () => {
  it("is true for the single selector and for a list of legs, false otherwise", async () => {
    const { tradesOptions } = await import("./backtest");
    expect(tradesOptions({ option: { right: "CE" } })).toBe(true);
    expect(tradesOptions({ options: [{ action: "BUY" }, { action: "SELL" }] })).toBe(true);
    expect(tradesOptions({ premium_breakout: { reference_time: "09:45" } })).toBe(true);
    expect(tradesOptions({ premium_breakout: null, options: [] })).toBe(false);
    expect(tradesOptions({ options: [] })).toBe(false);
    expect(tradesOptions({})).toBe(false);
    expect(tradesOptions(undefined)).toBe(false);
  });
});
