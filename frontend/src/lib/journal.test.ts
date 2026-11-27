import { describe, expect, it } from "vitest";
import { csvCell, csvFileName, filterBySymbol, migrateNotes, totals, tradeRange, tradesToCsv, truncatedNote, withSubtotals, type Trade } from "./journal";
import { loadNotes, parseTags, saveNotes, withNote, NOTES_KEY } from "./journalNotesStore";

const inst = { symbol: "NIFTY 50", segment: "IDX", expiry: null, strike: null, option_type: null };
function trade(id: string, day: string, exit_ts: string, net: string, over: Partial<Trade> = {}): Trade {
  return {
    id, instrument_id: "i1", instrument: inst, deployment_id: null, direction: "LONG", qty: 75, entry_order_id: `e-${id}`, entry_ts: "2026-11-27T04:00:00+00:00", entry_price: "24000.050000",
    exit_order_id: `x-${id}`, exit_ts, exit_price: "24010.150000", exit_day_ist: day, gross: net, costs: "0.00", net, exit_reason: "", ...over,
  };
}

describe("tradeRange", () => {
  it("turns an inclusive IST day range into [from, to) on the exit time", () => {
    expect(tradeRange("2026-11-27", "2026-11-30")).toEqual({ from: "2026-11-27T00:00:00+05:30", to: "2026-12-01T00:00:00+05:30" });
    expect(tradeRange("", "")).toEqual({});
    expect(tradeRange("2026-12-31", "2026-12-31")).toEqual({ from: "2026-12-31T00:00:00+05:30", to: "2027-01-01T00:00:00+05:30" });
    expect(tradeRange("27/11/2026", "")).toEqual({});
  });
});

describe("filters, subtotals and totals", () => {
  const all = [
    trade("a", "2026-11-27", "2026-11-27T06:00:00Z", "10.10"),
    trade("b", "2026-11-27", "2026-11-27T05:00:00Z", "-3.05", { instrument: { ...inst, symbol: "RELIANCE", segment: "EQ" } }),
    trade("c", "2026-11-26", "2026-11-26T05:00:00Z", "1.00"),
  ];

  it("filters by symbol text only", () => {
    expect(filterBySymbol(all, " reli ").map((t) => t.id)).toEqual(["b"]);
    expect(filterBySymbol(all, "").length).toBe(3);
  });

  it("groups by exit_day_ist, in the server's order, each day closed by an exact subtotal", () => {
    const rows = withSubtotals(all);
    expect(rows.map((r) => r.kind)).toEqual(["trade", "trade", "day", "trade", "day"]);
    expect(rows[2]).toMatchObject({ kind: "day", day: "2026-11-27", count: 2, net: "7.05" });
    expect(rows[4]).toMatchObject({ day: "2026-11-26", count: 1, net: "1.00" });
    expect(withSubtotals([])).toEqual([]);
    expect(totals(all)).toMatchObject({ net: "8.05", count: 3 });
  });

  it("does not float-drift a sum", () => {
    expect(totals([trade("p", "d", "t", "0.1"), trade("q", "d", "t", "0.2")]).net).toBe("0.3");
  });
});

describe("truncation note", () => {
  it("says how many of how many, only when truncated", () => {
    expect(truncatedNote({ items: new Array(500).fill(0) as never, total: 812, truncated: true })).toBe("Showing the newest 500 of 812; narrow the dates.");
    expect(truncatedNote({ items: [], total: 0, truncated: false })).toBeNull();
  });
});

describe("migrateNotes", () => {
  const trades = [trade("T1", "d", "t", "1"), trade("T2", "d", "t", "1")];
  it("moves a legacy order-id key to the trade id once, and keeps other notes", () => {
    const notes = { "e-T1.1>x-T1.2": { note: "old", tags: ["a"] }, "unrelated>key": { note: "k", tags: [] }, T2: { note: "new", tags: [] } };
    const out = migrateNotes(notes, trades);
    expect(out.changed).toBe(true);
    expect(out.notes).toEqual({ T1: { note: "old", tags: ["a"] }, "unrelated>key": { note: "k", tags: [] }, T2: { note: "new", tags: [] } });
    expect(migrateNotes(out.notes, trades).changed).toBe(false);
  });
  it("leaves a legacy note in place until its trade is loaded, and never overwrites a newer note", () => {
    const legacy = { "e-ZZ.1>x-ZZ.1": { note: "later", tags: [] } };
    expect(migrateNotes(legacy, trades)).toEqual({ notes: legacy, changed: false });
    const clash = migrateNotes({ T1: { note: "keep", tags: [] }, "e-T1.1>x-T1.1": { note: "old", tags: [] } }, trades);
    expect(clash.notes.T1?.note).toBe("keep");
    expect(clash.changed).toBe(false);
  });
});

describe("CSV", () => {
  const t = trade("k1", "2026-11-27", "2026-11-27T05:00:00+00:00", "716.15", {
    instrument: { ...inst, symbol: "NIFTY, 50" }, gross: "757.500000", costs: "41.350000", net: "716.150000", exit_reason: "=cmd|' /C calc'!A0",
    entry_ts: "2026-11-27T04:00:00+00:00", entry_price: "24000.050000", exit_price: "24010.150000",
  });
  const header = "Day (IST),Symbol,Side,Qty,Entry time (UTC),Entry price,Exit time (UTC),Exit price,Gross P&L,Costs,Net P&L,Exit reason,Tags,Note";

  it("escapes commas, quotes and newlines, and defuses formulas without touching numbers", () => {
    expect(csvCell('say "hi"')).toBe('"say ""hi"""');
    expect(csvCell("a\nb")).toBe('"a\nb"');
    expect(csvCell("=1+1")).toBe("'=1+1");
    expect(csvCell("-5", true)).toBe("-5");
    expect(csvCell("-5")).toBe("'-5");
  });

  it("writes the API strings unchanged, keyed notes included, without subtotals by default", () => {
    const csv = tradesToCsv([t], { k1: { note: 'chased "late"', tags: ["breakout", "A+"] } });
    const lines = csv.slice(1).split("\r\n");
    expect(csv.startsWith("\uFEFF")).toBe(true);
    expect(lines[0]).toBe(header);
    expect(lines[1]).toBe(`2026-11-27,"NIFTY, 50",LONG,75,2026-11-27T04:00:00+00:00,24000.050000,2026-11-27T05:00:00+00:00,24010.150000,757.500000,41.350000,716.150000,'=cmd|' /C calc'!A0,breakout; A+,"chased ""late"""`);
    expect(lines).toHaveLength(3);
    expect(lines[2]).toBe("");
  });

  it("adds exact day subtotal rows only when asked", () => {
    const other = trade("k2", "2026-11-27", "2026-11-27T04:30:00+00:00", "-3.05", { gross: "-3.050000", costs: "0.00", net: "-3.050000" });
    const without = tradesToCsv([t, other], {}).slice(1).split("\r\n");
    expect(without.filter((l) => l.includes("Day total"))).toEqual([]);
    const withTotals = tradesToCsv([t, other], {}, { subtotals: true }).slice(1).split("\r\n");
    expect(withTotals).toHaveLength(5);
    expect(withTotals[3]).toBe("2026-11-27,Day total,,2,,,,,754.450000,41.350000,713.100000,,,");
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
