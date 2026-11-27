import { describe, expect, it } from "vitest";
import type { PaperOrderDetail } from "../api/types";
import { mapLimit, csvCell, csvFileName, fillsFromOrders, filterTrades, pairTrades, tradesToCsv, totals, withSubtotals, type Trade } from "./journal";
import { loadNotes, parseTags, saveNotes, withNote, NOTES_KEY } from "./journalNotesStore";

const inst = { symbol: "NIFTY 50", segment: "IDX", expiry: null, strike: null, option_type: null };
let n = 0;
function order(side: "BUY" | "SELL", qty: number, price: string, fee: string, ts: string, reason = "", status = "FILLED", instrumentId = "i1"): PaperOrderDetail {
  n += 1;
  return {
    id: `o${n}`, account_id: "a", deployment_id: null, instrument_id: instrumentId, instrument: inst, mode: "paper", side, order_type: "MARKET", qty, ref_price: null, status, reason, decided_ts: ts,
    events: [], executions: [{ seq: 1, side, qty, price, fee, ts_utc: ts }],
  };
}

describe("pairTrades", () => {
  it("pairs a long round trip with exact gross, costs and net, and takes the exit reason from the exit order", () => {
    const { trades, open } = pairTrades(fillsFromOrders([
      order("BUY", 75, "24000.05", "20.10", "2026-11-27T04:00:00Z", "entry rules"),
      order("SELL", 75, "24010.15", "21.25", "2026-11-27T05:00:00Z", "trailing stop hit"),
    ]));
    expect(open).toEqual([]);
    expect(trades).toHaveLength(1);
    expect(trades[0]).toMatchObject({ direction: "LONG", qty: 75, gross: "757.50", costs: "41.35", net: "716.15", exitReason: "trailing stop hit", symbol: "NIFTY 50", day: "2026-11-27" });
  });

  it("does not drift on prices a float cannot hold", () => {
    const { trades } = pairTrades(fillsFromOrders([
      order("BUY", 3, "0.1", "0", "2026-11-27T04:00:00Z"), order("SELL", 3, "0.3", "0", "2026-11-27T05:00:00Z"),
    ]));
    expect(trades[0]?.gross).toBe("0.60");
  });

  it("pairs a short, with the entry price above the exit price winning", () => {
    const { trades } = pairTrades(fillsFromOrders([
      order("SELL", 10, "100.00", "1.00", "2026-11-27T04:00:00Z"), order("BUY", 10, "98.50", "1.00", "2026-11-27T05:00:00Z", "time exit"),
    ]));
    expect(trades[0]).toMatchObject({ direction: "SHORT", gross: "15.00", costs: "2.00", net: "13.00", exitReason: "time exit" });
  });

  it("splits a partial exit first in, first out and shares fees so they add up exactly", () => {
    const { trades, open } = pairTrades(fillsFromOrders([
      order("BUY", 10, "100.00", "1.00", "2026-11-27T04:00:00Z"),
      order("SELL", 4, "101.00", "0.40", "2026-11-27T05:00:00Z"),
      order("SELL", 6, "102.00", "0.60", "2026-11-27T06:00:00Z"),
    ]));
    expect(open).toEqual([]);
    expect(trades.map((t) => [t.qty, t.gross, t.costs])).toEqual([[6, "12.00", "1.20"], [4, "4.00", "0.80"]]);
    expect(totals(trades)).toMatchObject({ gross: "16.00", costs: "2.00", net: "14.00", count: 2 });
  });

  it("leaves an unclosed entry as an open position, not a trade, and ignores rejected orders", () => {
    const { trades, open } = pairTrades(fillsFromOrders([
      order("BUY", 5, "50", "1", "2026-11-27T04:00:00Z"), order("SELL", 5, "55", "1", "2026-11-27T05:00:00Z", "", "REJECTED"),
    ]));
    expect(trades).toEqual([]);
    expect(open).toEqual([{ symbol: "NIFTY 50", direction: "LONG", qty: 5 }]);
  });

  it("keeps instruments apart and puts the IST day on a late-UTC exit", () => {
    const { trades } = pairTrades(fillsFromOrders([
      order("BUY", 1, "10", "0", "2026-11-27T04:00:00Z", "", "FILLED", "a"), order("SELL", 1, "11", "0", "2026-11-27T05:00:00Z", "", "FILLED", "b"),
      order("SELL", 1, "12", "0", "2026-11-27T20:00:00Z", "", "FILLED", "a"),
    ]));
    expect(trades).toHaveLength(1);
    expect(trades[0]?.day).toBe("2026-11-28");
  });
});

describe("filters, subtotals and totals", () => {
  const trade = (key: string, day: string, exitTs: string, net: string, symbol = "NIFTY 50"): Trade => ({
    key, instrumentId: "i", symbol, direction: "LONG", qty: 1, entryTs: exitTs, entryPrice: "1", exitTs, exitPrice: "2", gross: net, costs: "0.00", net, exitReason: "", day,
  });
  const all = [trade("a", "2026-11-27", "2026-11-27T06:00:00Z", "10.10"), trade("b", "2026-11-27", "2026-11-27T05:00:00Z", "-3.05", "RELIANCE"), trade("c", "2026-11-26", "2026-11-26T05:00:00Z", "1.00")];

  it("filters by IST day range and symbol text", () => {
    expect(filterTrades(all, { from: "2026-11-27", to: "", symbol: "" }).map((t) => t.key)).toEqual(["a", "b"]);
    expect(filterTrades(all, { from: "", to: "2026-11-26", symbol: "" }).map((t) => t.key)).toEqual(["c"]);
    expect(filterTrades(all, { from: "", to: "", symbol: " reli " }).map((t) => t.key)).toEqual(["b"]);
    expect(filterTrades(all, { from: "2026-12-01", to: "", symbol: "" })).toEqual([]);
  });

  it("closes each day with an exact subtotal", () => {
    const rows = withSubtotals(all);
    expect(rows.map((r) => r.kind)).toEqual(["trade", "trade", "day", "trade", "day"]);
    expect(rows[2]).toMatchObject({ kind: "day", day: "2026-11-27", count: 2, net: "7.05" });
    expect(rows[4]).toMatchObject({ day: "2026-11-26", count: 1, net: "1.00" });
    expect(withSubtotals([])).toEqual([]);
  });
});

describe("CSV", () => {
  const trade: Trade = { key: "k1", instrumentId: "i", symbol: "NIFTY, 50", direction: "LONG", qty: 75, entryTs: "2026-11-27T04:00:00Z", entryPrice: "24000.05", exitTs: "2026-11-27T05:00:00Z", exitPrice: "24010.15",
    gross: "757.50", costs: "41.35", net: "716.15", exitReason: "=cmd|' /C calc'!A0", day: "2026-11-27" };

  it("escapes commas, quotes and newlines, and defuses formulas without touching numbers", () => {
    expect(csvCell('say "hi"')).toBe('"say ""hi"""');
    expect(csvCell("a\nb")).toBe('"a\nb"');
    expect(csvCell("=1+1")).toBe("'=1+1");
    expect(csvCell("-5", true)).toBe("-5");
    expect(csvCell("-5")).toBe("'-5");
  });

  it("writes the API strings unchanged with CRLF lines, a BOM, and the note and tags", () => {
    const csv = tradesToCsv([trade], { k1: { note: 'chased "late"', tags: ["breakout", "A+"] } });
    const lines = csv.slice(1).split("\r\n");
    expect(csv.startsWith("\uFEFF")).toBe(true);
    expect(lines[0]).toBe("Day (IST),Symbol,Side,Qty,Entry time (UTC),Entry price,Exit time (UTC),Exit price,Gross P&L,Costs,Net P&L,Exit reason,Tags,Note");
    expect(lines[1]).toBe(`2026-11-27,"NIFTY, 50",LONG,75,2026-11-27T04:00:00Z,24000.05,2026-11-27T05:00:00Z,24010.15,757.50,41.35,716.15,'=cmd|' /C calc'!A0,breakout; A+,"chased ""late"""`);
    expect(lines[2]).toBe("");
  });

  it("names the file safely", () => {
    expect(csvFileName("Main paper/1", "2026-11-01", "")).toBe("journal-Main-paper-1-2026-11-01-today.csv");
    expect(csvFileName("???", "", "")).toBe("journal-account-start-today.csv");
  });
});

describe("journalNotesStore", () => {
  it("parses tags: trims, de-duplicates ignoring case, caps count and length", () => {
    expect(parseTags(" Breakout, breakout ;news\n, ")).toEqual(["Breakout", "news"]);
    expect(parseTags(Array.from({ length: 12 }, (_, i) => `t${i}`).join(",")).length).toBe(8);
    expect(parseTags("x".repeat(40))[0]).toHaveLength(24);
  });
  it("round-trips through storage and treats corrupt data as empty", () => {
    const mem: Record<string, string> = {};
    const storage = { getItem: (k: string) => mem[k] ?? null, setItem: (k: string, v: string) => { mem[k] = v; } };
    saveNotes(storage, withNote({}, "k", { note: " good ", tags: ["a"] }));
    expect(loadNotes(storage)).toEqual({ k: { note: "good", tags: ["a"] } });
    mem[NOTES_KEY] = "{not json";
    expect(loadNotes(storage)).toEqual({});
    mem[NOTES_KEY] = JSON.stringify({ ok: { note: "n", tags: [] }, bad: { note: 5 }, worse: "x" });
    expect(Object.keys(loadNotes(storage))).toEqual(["ok"]);
  });
  it("removes an entry when the note and tags are both empty", () => {
    expect(withNote({ k: { note: "x", tags: [] } }, "k", { note: "  ", tags: [] })).toEqual({});
  });
});

describe("mapLimit", () => {
  it("keeps order, never exceeds the limit, and reports progress", async () => {
    let live = 0;
    let peak = 0;
    const progress: number[] = [];
    const out = await mapLimit([1, 2, 3, 4, 5], 2, async (x) => {
      live += 1; peak = Math.max(peak, live);
      await new Promise((r) => setTimeout(r, 5 - x));
      live -= 1;
      return x * 10;
    }, (d) => progress.push(d));
    expect(out).toEqual([10, 20, 30, 40, 50]);
    expect(peak).toBe(2);
    expect(progress[progress.length - 1]).toBe(5);
    expect(await mapLimit([], 3, async (x: number) => x)).toEqual([]);
  });
});
