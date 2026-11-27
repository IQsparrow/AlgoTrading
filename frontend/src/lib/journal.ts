import type { ClosedTrade, TradesPage } from "../api/paper";
import { sumDecimalStrings } from "./format";
import type { NotesMap } from "./journalNotesStore";
import { describeInstrument } from "./paper";
import { shiftDay } from "./summary";

export type Trade = ClosedTrade;

export function tradeSymbol(trade: Pick<ClosedTrade, "instrument">): string {
  return describeInstrument(trade.instrument, "Instrument unavailable");
}

export interface JournalFilter {
  from: string;
  to: string;
  symbol: string;
}

const IST = "+05:30";

/** The API takes the exit time as [from, to): an inclusive IST day range becomes midnight to the next midnight. */
export function tradeRange(from: string, to: string): { from?: string; to?: string } {
  const out: { from?: string; to?: string } = {};
  if (/^\d{4}-\d{2}-\d{2}$/.test(from)) out.from = `${from}T00:00:00${IST}`;
  if (/^\d{4}-\d{2}-\d{2}$/.test(to)) out.to = `${shiftDay(to, 1)}T00:00:00${IST}`;
  return out;
}

/** The symbol box filters what the server returned; the date range is the server's job. */
export function filterBySymbol(trades: Trade[], symbol: string): Trade[] {
  const needle = symbol.trim().toLowerCase();
  return needle === "" ? trades : trades.filter((t) => tradeSymbol(t).toLowerCase().includes(needle));
}

export type JournalRow =
  | { kind: "trade"; key: string; trade: Trade }
  | { kind: "day"; key: string; day: string; count: number; gross: string; costs: string; net: string };

function subtotal(day: string, group: Trade[]): JournalRow {
  return {
    kind: "day", key: `day:${day}`, day, count: group.length,
    gross: sumDecimalStrings(group.map((t) => t.gross)) ?? "0", costs: sumDecimalStrings(group.map((t) => t.costs)) ?? "0", net: sumDecimalStrings(group.map((t) => t.net)) ?? "0",
  };
}

/** Trades in the order given (newest exit first), each exit_day_ist closed by its subtotal. */
export function withSubtotals(trades: Trade[]): JournalRow[] {
  const rows: JournalRow[] = [];
  let group: Trade[] = [];
  const close = () => {
    const first = group[0];
    if (first) rows.push(subtotal(first.exit_day_ist, group));
    group = [];
  };
  for (const trade of trades) {
    if (group.length > 0 && group[0]!.exit_day_ist !== trade.exit_day_ist) close();
    group.push(trade);
    rows.push({ kind: "trade", key: trade.id, trade });
  }
  close();
  return rows;
}

export function totals(trades: Trade[]): { gross: string; costs: string; net: string; count: number } {
  return {
    gross: sumDecimalStrings(trades.map((t) => t.gross)) ?? "0", costs: sumDecimalStrings(trades.map((t) => t.costs)) ?? "0",
    net: sumDecimalStrings(trades.map((t) => t.net)) ?? "0", count: trades.length,
  };
}

export function truncatedNote(page: Pick<TradesPage, "items" | "total" | "truncated">): string | null {
  return page.truncated ? `Showing the newest ${page.items.length} of ${page.total}; narrow the dates.` : null;
}

/** Notes made before D103 were keyed "<entry order>.<seq>><exit order>.<seq>". Move each to the matching trade id, once. */
export function migrateNotes(notes: NotesMap, trades: Trade[]): { notes: NotesMap; changed: boolean } {
  const next: NotesMap = { ...notes };
  let changed = false;
  for (const [key, value] of Object.entries(notes)) {
    const m = /^([^.>]+)\.\d+>([^.>]+)\.\d+$/.exec(key);
    if (!m) continue;
    const trade = trades.find((t) => t.entry_order_id === m[1] && t.exit_order_id === m[2] && next[t.id] === undefined);
    if (!trade) continue;
    next[trade.id] = value;
    delete next[key];
    changed = true;
  }
  return { notes: next, changed };
}

/** One CSV cell. Text that a spreadsheet would run as a formula gets a leading apostrophe; numbers are left alone. */
export function csvCell(value: string, numeric = false): string {
  const safe = !numeric && /^[=+\-@\t\r]/.test(value) ? `'${value}` : value;
  return /[",\r\n]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe;
}

export const CSV_HEADER = ["Day (IST)", "Symbol", "Side", "Qty", "Entry time (UTC)", "Entry price", "Exit time (UTC)", "Exit price", "Gross P&L", "Costs", "Net P&L", "Exit reason", "Tags", "Note"];

/**
 * Trade rows with the API strings as they are, so a spreadsheet sums them exactly. CRLF endings and a BOM for Excel.
 * Day subtotal rows are optional because they repeat the trade sums: they are marked "Day total" in the Symbol column.
 */
export function tradesToCsv(trades: Trade[], notes: NotesMap, options: { subtotals?: boolean } = {}): string {
  const lines = [CSV_HEADER.map((h) => csvCell(h)).join(",")];
  for (const row of withSubtotals(trades)) {
    if (row.kind === "day") {
      if (!options.subtotals) continue;
      lines.push([csvCell(row.day), csvCell("Day total"), "", csvCell(String(row.count), true), "", "", "", "", csvCell(row.gross, true), csvCell(row.costs, true), csvCell(row.net, true), "", "", ""].join(","));
      continue;
    }
    const t = row.trade;
    const n = notes[t.id];
    lines.push([
      csvCell(t.exit_day_ist), csvCell(tradeSymbol(t)), csvCell(t.direction), csvCell(String(t.qty), true), csvCell(t.entry_ts), csvCell(t.entry_price, true), csvCell(t.exit_ts),
      csvCell(t.exit_price, true), csvCell(t.gross, true), csvCell(t.costs, true), csvCell(t.net, true), csvCell(t.exit_reason), csvCell((n?.tags ?? []).join("; ")), csvCell(n?.note ?? ""),
    ].join(","));
  }
  return `\uFEFF${lines.join("\r\n")}\r\n`;
}

export function csvFileName(accountName: string, from: string, to: string): string {
  const safe = accountName.replace(/[^A-Za-z0-9_-]+/g, "-").replace(/^-+|-+$/g, "") || "account";
  return `journal-${safe}-${from || "start"}-${to || "today"}.csv`;
}
