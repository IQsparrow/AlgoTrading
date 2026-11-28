import { describe, expect, it } from "vitest";
import type { BacktestTrade, ReportPosition } from "../api/types";
import { featureSkips, groupPositions, positionReason, positionsSummary, structureLabel, tradeLegs } from "./positions";

const trade = (seq: number, extra: Partial<BacktestTrade["costs_json"]> = {}): BacktestTrade => ({
  seq, side: "BUY", qty: 50, entry_ts: "", entry_price: "100", exit_ts: "", exit_price: "102", exit_reason: "partial exit 1", gross_pnl: "100", costs: "5", pnl: "95", mae: "0", mfe: "0",
  costs_json: { buy: {}, sell: {}, ...extra },
});
const position = (n: number, rows: number[]): ReportPosition => ({ position: n, rows, qty: 100, entry_ts: "", exit_ts: "", exit_reason: "target hit", gross_pnl: "1", costs: "1", net_pnl: "0" });

describe("positions", () => {
  it("groups trade rows under their position in order, leaving out a row that is not there", () => {
    const groups = groupPositions([position(1, [1, 2, 9]), position(2, [3])], [trade(1), trade(2), trade(3)]);
    expect(groups.map((g) => g.trades.map((t) => t.seq))).toEqual([[1, 2], [3]]);
  });

  it("returns nothing for a run without positions", () => {
    expect(groupPositions(undefined, [trade(1)])).toEqual([]);
    expect(groupPositions([], [trade(1)])).toEqual([]);
  });

  it("reads legs and structure from a row, and neither from a plain one", () => {
    const withLegs = trade(1, { structure: "NET_CREDIT", legs: [{ leg: 1, action: "SELL", right: "CE", strike: "24000", expiry: "", symbol: "X", ratio: 1, qty: 50, entry_price: "1", exit_price: "1", gross_pnl: "0", costs: "0", net_pnl: "0", margin: null }] });
    expect(tradeLegs(withLegs)).toHaveLength(1);
    expect(structureLabel(withLegs)).toBe("Net credit");
    expect(structureLabel(trade(1, { structure: "NET_DEBIT" }))).toBe("Net debit");
    expect(tradeLegs(trade(1))).toEqual([]);
    expect(structureLabel(trade(1))).toBeNull();
  });

  it("words the reasons, the summary and the skipped notes", () => {
    expect(positionReason("stop at entry hit")).toBe("Stop at entry hit");
    expect(positionReason("")).toBe("--");
    expect(positionsSummary(1, 1)).toBe("1 position · 1 trade row");
    expect(positionsSummary(3, 5)).toBe("3 positions · 5 trade rows");
    const skipped = [{ ts: "a", reason: "PARTIAL_EXIT: position 1: step 2 skipped" }, { ts: "b", reason: "REAL_PREMIUM missing" }, { ts: "c", reason: "no cash" }];
    expect(featureSkips(skipped).map((s) => s.ts)).toEqual(["a", "b"]);
  });
});
