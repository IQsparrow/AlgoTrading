import { describe, expect, it } from "vitest";
import type { FxCandleRow, FxMarket } from "../api/fx";
import {
  BRIDGE_TIMEFRAME, EMPTY_COSTS, MAX_BACKTEST_LEVERAGE, ZONE_NOTE, accountLeverage, costFields, cursorSeconds, formatChartTime, mergeRows, rowsUpTo, costProblems, formatPrice, fxCostRows, fxMarketText, isSynthetic, lastQuote, money,
  quoteFrom, runOptions, runProblems, sessionNames, sizeProblems, sourceLabel, toFxBars, utcRange, type RunForm,
} from "./fx";

const row = (ts: string, close: string, spread: string | null): FxCandleRow => [ts, "1.08", "1.09", "1.07", close, "10", null, [], spread];

describe("bid and ask", () => {
  it("puts half the spread on each side of the mid, exactly", () => {
    expect(quoteFrom("1.080100", "0.000200", "0.0001")).toEqual({ bid: "1.0800000", ask: "1.0802000", spreadPips: "2.0" });
    expect(quoteFrom("150.123", "0.015", "0.01")).toEqual({ bid: "150.1155", ask: "150.1305", spreadPips: "1.5" });
    expect(quoteFrom("1.08", "0.00009", "0.0001")?.spreadPips).toBe("0.9");
  });

  it("gives nothing for a missing, negative or malformed spread", () => {
    expect(quoteFrom("1.08", null, "0.0001")).toBeNull();
    expect(quoteFrom("1.08", "-0.0001", "0.0001")).toBeNull();
    expect(quoteFrom("abc", "0.0001", "0.0001")).toBeNull();
    expect(quoteFrom("1.08", "0.0001", "0")).toBeNull();
  });

  it("reads the newest row whatever the order", () => {
    const rows = [row("2026-11-25T11:00:00+00:00", "1.0900", "0.0002"), row("2026-11-25T10:00:00+00:00", "1.0800", "0.0004")];
    expect(lastQuote(rows, "0.0001")).toMatchObject({ mid: "1.0900", bid: "1.08990", ask: "1.09010", ts: "2026-11-25T11:00:00+00:00" });
    expect(lastQuote([], "0.0001")).toBeNull();
    expect(lastQuote([row("2026-11-25T10:00:00+00:00", "1.08", null)], "0.0001")).toBeNull();
  });
});

describe("display helpers", () => {
  it("formats a price to the pair's decimals and labels the data source", () => {
    expect(formatPrice("1.0800000", 5)).toBe("1.08000");
    expect(formatPrice("150.1155", 3)).toBe("150.116");
    expect(formatPrice(null, 5)).toBe("--");
    expect([sourceLabel("fx_synthetic"), sourceLabel("fx_csv"), sourceLabel("")]).toEqual(["SYNTHETIC", "CSV", "No data yet"]);
    expect(isSynthetic("fx_synthetic")).toBe(true);
    expect(isSynthetic("fx_csv")).toBe(false);
  });

  it("always names the currency with money", () => {
    expect(money("1234.5", "USD")).toBe("USD 1,234.50");
    expect(money("-68168.88", "INR")).toBe("INR −68,168.88");
    expect(money(null, "USD")).toBe("--");
  });

  it("makes chart bars ascending and unique, skipping bad times", () => {
    const bars = toFxBars([row("2026-11-25T11:00:00Z", "1.09", null), row("bad", "1", null), row("2026-11-25T10:00:00Z", "1.08", null), row("2026-11-25T11:00:00Z", "1.10", null)]);
    expect(bars.map((b) => b.close)).toEqual([1.08, 1.1]);
  });

  it("orders the cost rows and explains each", () => {
    const rows = fxCostRows({ total: "7", swap: "-2", spread: "20", commission: "9", slippage: "0", total_with_spread: "27" });
    expect(rows.map((r) => r.key)).toEqual(["commission", "swap", "total", "spread", "slippage", "total_with_spread"]);
    expect(rows[3].note).toBe("included in the fill prices");
  });
});

describe("market text", () => {
  const open: FxMarket = { badge: "GLOBAL-SIM", as_of: "", is_open: true, trading_day: "2026-11-25", sessions: ["london", "new_york"], closes_at: "2026-11-27T22:00:00+00:00", opens_at: null, hours: "" };

  it("names the active sessions and the close in IST", () => {
    expect(fxMarketText(open, false)).toEqual({ tone: "green", text: "Forex open · London · New York · closes Sat 03:30 IST" });
    expect(sessionNames(["sydney", "tokyo"])).toBe("Sydney · Tokyo");
  });

  it("says when a closed market opens, and handles loading and failure", () => {
    const closed = { ...open, is_open: false, sessions: [], closes_at: null, opens_at: "2026-11-29T22:00:00+00:00" };
    expect(fxMarketText(closed, false)).toEqual({ tone: "grey", text: "Forex closed · opens Mon 03:30 IST" });
    expect(fxMarketText(null, false).text).toBe("Forex ...");
    expect(fxMarketText(null, true)).toEqual({ tone: "red", text: "Forex status unavailable" });
  });
});

describe("forms", () => {
  it("checks the size form", () => {
    const good = { equity: "10000", riskPercent: "1", stopPips: "25", currency: "USD", leverage: "30", maxLots: "" };
    expect(sizeProblems(good)).toEqual({});
    const bad = sizeProblems({ equity: "", riskPercent: "150", stopPips: "0", currency: "usd", leverage: "x", maxLots: "-1" });
    expect(Object.keys(bad).sort()).toEqual(["currency", "equity", "leverage", "maxLots", "riskPercent", "stopPips"]);
    expect(bad.riskPercent).toBe("Risk percent cannot be more than 100.");
    expect(bad.stopPips).toBe("Stop distance must be more than 0.");
  });

  it("sends only the cost fields that were filled in, as strings", () => {
    expect(costFields(EMPTY_COSTS)).toEqual({});
    expect(costFields({ ...EMPTY_COSTS, commission: " 3.5 ", swapLong: "-0.6", commissionCurrency: "EUR" })).toEqual({
      commission_per_lot: "3.5", commission_currency: "EUR", swap_long_pips: "-0.6",
    });
    expect(costProblems({ ...EMPTY_COSTS, swapLong: "-0.6", spreadPips: "1.2" })).toEqual({});
    const bad = costProblems({ ...EMPTY_COSTS, spreadPips: "-1", swapShort: "abc", commission: "2", commissionCurrency: "dollars" });
    expect(Object.keys(bad).sort()).toEqual(["commissionCurrency", "spreadPips", "swapShort"]);
  });

  const run: RunForm = { versionId: "v1", pairId: "p1", fromDate: "2026-11-01", toDate: "2026-11-27", capital: "10000", currency: "USD", leverage: "30", maxLots: "", flatten: false };

  it("checks the backtest form", () => {
    expect(runProblems(run)).toEqual({});
    const bad = runProblems({ ...run, versionId: "", pairId: "", fromDate: "2026-12-01", capital: "100.123", leverage: "600", currency: "US" });
    expect(Object.keys(bad).sort()).toEqual(["capital", "currency", "leverage", "pairId", "toDate", "versionId"]);
    expect(runProblems({ ...run, fromDate: "nope" }).fromDate).toBe("Enter the date as YYYY-MM-DD.");
    expect(runProblems({ ...run, leverage: "0.5" }).leverage).toBe("Leverage must be between 1 and 500.");
  });

  it("builds the run options and whole UTC days", () => {
    expect(runOptions({ ...run, maxLots: "0.5", flatten: true }, { ...EMPTY_COSTS, slippagePips: "0.2" })).toEqual({
      account_currency: "USD", leverage: "30", flatten_before_weekend: true, max_lots: "0.5", cost_model: { slippage_pips: "0.2" },
    });
    expect(runOptions(run, EMPTY_COSTS)).not.toHaveProperty("max_lots");
    expect(utcRange("2026-11-01", "2026-11-27")).toEqual({ from_ts: "2026-11-01T00:00:00Z", to_ts: "2026-11-27T23:59:59Z" });
  });
});

describe("chart time zone and replay rows", () => {
  // 2026-11-26 21:00 UTC is 02:30 IST the next day.
  const at = Date.parse("2026-11-26T21:00:00Z") / 1000;

  it("formats the same instant in UTC and in IST", () => {
    expect(formatChartTime(at, "UTC", "time")).toBe("21:00");
    expect(formatChartTime(at, "IST", "time")).toBe("02:30");
    expect(formatChartTime(at, "UTC", "date")).toBe("26 Nov");
    expect(formatChartTime(at, "IST", "date")).toBe("27 Nov");
    expect(formatChartTime(at, "IST", "full")).toContain("27 Nov 2026");
    expect(ZONE_NOTE.UTC).toBe("Time axis: UTC");
    expect(ZONE_NOTE.IST).toContain("IST");
  });

  const rows = [row("2026-11-26T20:00:00+00:00", "1.0805", "0.0002"), row("2026-11-26T21:00:00+00:00", "1.0810", "0.0002"), row("2026-11-26T22:00:00+00:00", "1.0820", "0.0002")];

  it("keeps only rows at or before the cursor", () => {
    expect(cursorSeconds(rows)).toBe(Date.parse("2026-11-26T22:00:00Z") / 1000);
    expect(rowsUpTo(rows, at).map((r) => r[4])).toEqual(["1.0805", "1.0810"]);
    expect(rowsUpTo(rows, at - 1).map((r) => r[4])).toEqual(["1.0805"]);
    expect(cursorSeconds([])).toBeNull();
  });

  it("merges rows ascending and unique by time", () => {
    const merged = mergeRows([rows[0], rows[2]], [rows[1], { ...rows[2] } as FxCandleRow]);
    expect(merged.map((r) => r[0])).toEqual(rows.map((r) => r[0]));
  });
});

describe("broker backtest options", () => {
  const form: RunForm = { versionId: "v", pairId: "p", fromDate: "2026-01-05", toDate: "2026-01-09", capital: "10000", currency: "EUR", leverage: "100", maxLots: "", flatten: false };
  const costs = { ...EMPTY_COSTS, spreadPips: "1", swapLong: "-1", swapShort: "-2", slippagePips: "0.2", commission: "3.5" };

  it("never sends a spread or a swap for a broker symbol: they come from the stored bars and the symbol", () => {
    expect(runOptions(form, costs, true).cost_model).toEqual({ slippage_pips: "0.2", commission_per_lot: "3.5", commission_currency: "USD" });
    expect(runOptions(form, costs).cost_model).toMatchObject({ spread_pips: "1", swap_long_pips: "-1", swap_short_pips: "-2" });
  });

  it("starts at the account's leverage, never above what a backtest allows", () => {
    expect(accountLeverage(100)).toBe("100");
    expect(accountLeverage(2000)).toBe(String(MAX_BACKTEST_LEVERAGE));
  });

  it("names a stored timeframe as the bridge does", () => {
    expect(BRIDGE_TIMEFRAME["15m"]).toBe("M15");
    expect(BRIDGE_TIMEFRAME["60m"]).toBe("H1");
    expect(BRIDGE_TIMEFRAME["1d"]).toBe("D1");
  });
});
