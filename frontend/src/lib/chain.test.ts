import { describe, expect, it } from "vitest";
import type { ChainRow } from "../api/types";
import {
  cell,
  chainPollMs,
  dataSourceLabel,
  defaultAsOf,
  defaultExpiry,
  groupByStrike,
  isItm,
  ivCell,
  ivSourceLabel,
  oiCell,
  rowNote,
  todayIst,
} from "./chain";

function row(strike: string, right: "CE" | "PE", overrides: Partial<ChainRow> = {}): ChainRow {
  return {
    symbol: `NIFTY-${strike}-${right}`,
    right,
    strike,
    premium: "100.00",
    bid: null,
    ask: null,
    oi: null,
    iv: "0.15",
    delta: "0.5",
    gamma: null,
    theta: null,
    vega: null,
    ...overrides,
  };
}

describe("groupByStrike", () => {
  it("makes one row per strike, ascending, with both sides", () => {
    const rows = [
      row("24100", "PE"),
      row("24000", "CE"),
      row("24100", "CE"),
      row("24000", "PE"),
      row("23900", "CE"),
    ];
    const grouped = groupByStrike(rows, "24000");
    expect(grouped.map((g) => g.strike)).toEqual(["23900", "24000", "24100"]);
    expect(grouped[1]?.ce?.right).toBe("CE");
    expect(grouped[1]?.pe?.right).toBe("PE");
  });

  it("leaves the missing side empty", () => {
    const grouped = groupByStrike([row("23900", "CE")], "24000");
    expect(grouped[0]?.pe).toBeNull();
  });

  it("flags only the ATM strike, comparing numbers not text", () => {
    const grouped = groupByStrike([row("24000", "CE"), row("24050", "CE")], "24000.000000");
    expect(grouped.map((g) => g.isAtm)).toEqual([true, false]);
  });

  it("sorts numerically, not as text", () => {
    const grouped = groupByStrike([row("9000", "CE"), row("10000", "CE"), row("950", "CE")], "9000");
    expect(grouped.map((g) => g.strike)).toEqual(["950", "9000", "10000"]);
  });

  it("returns nothing for an empty chain", () => {
    expect(groupByStrike([], "24000")).toEqual([]);
  });
});

describe("cells", () => {
  it("shows -- when a value is missing", () => {
    expect(cell(null)).toBe("--");
    expect(cell(undefined)).toBe("--");
    expect(cell("")).toBe("--");
    expect(ivCell(null)).toBe("--");
    expect(oiCell(null)).toBe("--");
  });

  it("rounds for display", () => {
    expect(cell("105.1100")).toBe("105.11");
    expect(cell("0.503", 3)).toBe("0.503");
    expect(oiCell("125000")).toBe("125,000");
    expect(cell("24123.4567")).toBe("24,123.46");
  });

  it("shows IV as a percent", () => {
    expect(ivCell("0.15")).toBe("15.0%");
    expect(ivCell("0.2034")).toBe("20.3%");
  });

  it("does not show NaN", () => {
    expect(cell("abc")).toBe("--");
    expect(ivCell("abc")).toBe("--");
  });
});

describe("labels", () => {
  it("names the data source", () => {
    expect(dataSourceLabel("synthetic")).toBe("SYNTHETIC");
    expect(dataSourceLabel("SYNTHETIC")).toBe("SYNTHETIC");
    expect(dataSourceLabel("flattrade_live")).toBe("REAL");
    expect(dataSourceLabel("fx_synthetic")).toBe("SYNTHETIC");
    expect(dataSourceLabel("bhavcopy")).toBe("REAL");
  });

  it("names the IV source", () => {
    expect(ivSourceLabel({ iv_source: "assumed" })).toBe("assumed");
    expect(ivSourceLabel({ iv_source: "market" })).toBe("market");
  });

  it("explains a live row with no IV", () => {
    expect(rowNote(row("24000", "CE", { usable: true }))).toBe("");
    expect(rowNote(row("24000", "CE"))).toBe(""); // synthetic rows carry no flag
    expect(rowNote(row("24000", "CE", { usable: false }))).toBe("no quote");
    expect(rowNote(row("24000", "CE", { usable: false, bid: "99", ask: "101" }))).toBe(
      "quote not usable",
    );
    expect(rowNote(null)).toBe("");
  });
});

describe("polling", () => {
  it("polls every 3 s in live mode and never for the as-of snapshot", () => {
    expect(chainPollMs("live")).toBe(3000);
    expect(chainPollMs("asof")).toBeNull();
  });
});

describe("dates", () => {
  it("reads today in IST whatever the machine's zone", () => {
    // 20:00 UTC on 26 Nov is already 27 Nov 01:30 in IST.
    expect(todayIst(new Date("2026-11-26T20:00:00Z"))).toBe("2026-11-27");
    expect(todayIst(new Date("2026-11-26T10:00:00Z"))).toBe("2026-11-26");
  });

  it("never offers an as-of date after the expiry", () => {
    expect(defaultAsOf("2026-12-03", "2026-11-27")).toBe("2026-11-27");
    expect(defaultAsOf("2026-11-20", "2026-11-27")).toBe("2026-11-20");
    expect(defaultAsOf("2026-11-27", "2026-11-27")).toBe("2026-11-27");
  });

  it("offers the nearest expiry not before today", () => {
    const days = ["2026-11-19", "2026-11-26", "2026-12-03", "2026-12-10"];
    expect(defaultExpiry(days, "2026-11-27")).toBe("2026-12-03");
    expect(defaultExpiry(days, "2026-11-26")).toBe("2026-11-26");
    expect(defaultExpiry(days, "2027-01-01")).toBe("2026-12-10");
    expect(defaultExpiry([], "2026-11-27")).toBe("");
  });
});

describe("isItm", () => {
  it("puts calls in the money below the spot and puts above it", () => {
    expect(isItm("CE", "23900", "24012.5")).toBe(true);
    expect(isItm("CE", "24100", "24012.5")).toBe(false);
    expect(isItm("PE", "24100", "24012.5")).toBe(true);
    expect(isItm("PE", "23900", "24012.5")).toBe(false);
  });
  it("treats a strike equal to the spot, however written, as at the money", () => {
    expect(isItm("CE", "24000", "24000.000000")).toBe(false);
    expect(isItm("PE", "24000", "24000.000000")).toBe(false);
  });
  it("is false when a value is not a number", () => {
    expect(isItm("CE", "abc", "24000")).toBe(false);
  });
});
