import type { InstrumentDisplay, PaperOrderDetail } from "../api/types";
import { describeInstrument } from "./paper";
import { istDay } from "./deployments";
import { sumDecimalStrings } from "./format";
import type { NotesMap } from "./journalNotesStore";

/* Money here is exact: decimal strings become scaled BigInts, never floats. */

interface Dec {
  units: bigint;
  scale: number;
}

function parse(text: string): Dec | null {
  const m = /^(-?)(\d+)(?:\.(\d+))?$/.exec(text.trim());
  if (!m) return null;
  const frac = m[3] ?? "";
  const units = BigInt(`${m[2]}${frac}`);
  return { units: m[1] === "-" ? -units : units, scale: frac.length };
}

function rescale(d: Dec, scale: number): bigint {
  return d.units * 10n ** BigInt(scale - d.scale);
}

function show(units: bigint, scale: number): string {
  const negative = units < 0n;
  const digits = (negative ? -units : units).toString().padStart(scale + 1, "0");
  const whole = digits.slice(0, digits.length - scale);
  const frac = digits.slice(digits.length - scale);
  return `${negative ? "-" : ""}${whole}${scale > 0 ? `.${frac}` : ""}`;
}

/** fee * part / whole, rounded half up at the fee's own scale; the last part takes what is left so the parts always add up. */
function share(fee: Dec, part: number, whole: number): Dec {
  if (part === whole) return fee;
  const numerator = fee.units * BigInt(part) * 2n + BigInt(whole);
  return { units: numerator / (BigInt(whole) * 2n), scale: fee.scale };
}

export interface Fill {
  key: string;
  orderId: string;
  instrumentId: string;
  instrument: InstrumentDisplay | null;
  side: "BUY" | "SELL";
  qty: number;
  price: string;
  fee: string;
  ts: string;
  reason: string;
}

/** Executions of filled orders, oldest first. */
export function fillsFromOrders(orders: PaperOrderDetail[]): Fill[] {
  const fills: Fill[] = [];
  for (const order of orders) {
    if (order.status !== "FILLED") continue;
    for (const ex of order.executions) {
      if (ex.ts_utc === null || (ex.side !== "BUY" && ex.side !== "SELL")) continue;
      fills.push({
        key: `${order.id}.${ex.seq}`, orderId: order.id, instrumentId: order.instrument_id, instrument: order.instrument ?? null,
        side: ex.side, qty: ex.qty, price: ex.price, fee: ex.fee, ts: ex.ts_utc, reason: order.reason,
      });
    }
  }
  return fills.sort((a, b) => a.ts.localeCompare(b.ts) || a.key.localeCompare(b.key));
}

export interface Trade {
  key: string;
  instrumentId: string;
  symbol: string;
  direction: "LONG" | "SHORT";
  qty: number;
  entryTs: string;
  entryPrice: string;
  exitTs: string;
  exitPrice: string;
  gross: string;
  costs: string;
  net: string;
  exitReason: string;
  /** IST day of the exit. */
  day: string;
}

export interface OpenPosition {
  symbol: string;
  direction: "LONG" | "SHORT";
  qty: number;
}

interface Lot {
  fill: Fill;
  left: number;
  feeLeft: Dec;
}

/** First in, first out per instrument. A fill against the open side closes lots; any surplus opens the other direction. */
export function pairTrades(fills: Fill[]): { trades: Trade[]; open: OpenPosition[] } {
  const trades: Trade[] = [];
  const books = new Map<string, Lot[]>();
  for (const fill of fills) {
    const book = books.get(fill.instrumentId) ?? [];
    books.set(fill.instrumentId, book);
    let remaining = fill.qty;
    let feeLeft = parse(fill.fee) ?? { units: 0n, scale: 2 };
    while (remaining > 0 && book.length > 0 && book[0]!.fill.side !== fill.side) {
      const lot = book[0]!;
      const matched = Math.min(lot.left, remaining);
      const entryFee = share(lot.feeLeft, matched, lot.left);
      const exitFee = share(feeLeft, matched, remaining);
      const entry = parse(lot.fill.price);
      const exit = parse(fill.price);
      if (entry && exit) {
        const scale = Math.max(entry.scale, exit.scale, entryFee.scale, exitFee.scale, 2);
        const direction = lot.fill.side === "BUY" ? "LONG" : "SHORT";
        const move = direction === "LONG" ? rescale(exit, scale) - rescale(entry, scale) : rescale(entry, scale) - rescale(exit, scale);
        const gross = move * BigInt(matched);
        const costs = rescale(entryFee, scale) + rescale(exitFee, scale);
        trades.push({
          key: `${lot.fill.key}>${fill.key}`, instrumentId: fill.instrumentId, symbol: describeInstrument(fill.instrument, "Instrument unavailable"),
          direction, qty: matched, entryTs: lot.fill.ts, entryPrice: lot.fill.price, exitTs: fill.ts, exitPrice: fill.price,
          gross: show(gross, scale), costs: show(costs, scale), net: show(gross - costs, scale), exitReason: fill.reason, day: istDay(new Date(fill.ts)),
        });
      }
      lot.feeLeft = { units: lot.feeLeft.units - entryFee.units, scale: lot.feeLeft.scale };
      lot.left -= matched;
      feeLeft = { units: feeLeft.units - exitFee.units, scale: feeLeft.scale };
      remaining -= matched;
      if (lot.left === 0) book.shift();
    }
    if (remaining > 0) book.push({ fill, left: remaining, feeLeft });
  }
  const open: OpenPosition[] = [];
  for (const book of books.values()) {
    const qty = book.reduce((sum, lot) => sum + lot.left, 0);
    const head = book[0];
    if (head && qty > 0) open.push({ symbol: describeInstrument(head.fill.instrument, "Instrument unavailable"), direction: head.fill.side === "BUY" ? "LONG" : "SHORT", qty });
  }
  return { trades: trades.sort((a, b) => b.exitTs.localeCompare(a.exitTs) || a.key.localeCompare(b.key)), open };
}

export interface JournalFilter {
  from: string;
  to: string;
  symbol: string;
}

/** Days are IST dates of the exit; an empty bound is open. */
export function filterTrades(trades: Trade[], filter: JournalFilter): Trade[] {
  const needle = filter.symbol.trim().toLowerCase();
  return trades.filter((t) => (filter.from === "" || t.day >= filter.from) && (filter.to === "" || t.day <= filter.to)
    && (needle === "" || t.symbol.toLowerCase().includes(needle)));
}

export type JournalRow =
  | { kind: "trade"; key: string; trade: Trade }
  | { kind: "day"; key: string; day: string; count: number; gross: string; costs: string; net: string };

/** Trades newest first, each IST day closed by its subtotal. */
export function withSubtotals(trades: Trade[]): JournalRow[] {
  const rows: JournalRow[] = [];
  let group: Trade[] = [];
  const close = () => {
    const first = group[0];
    if (!first) return;
    rows.push({
      kind: "day", key: `day:${first.day}`, day: first.day, count: group.length,
      gross: sumDecimalStrings(group.map((t) => t.gross)) ?? "0", costs: sumDecimalStrings(group.map((t) => t.costs)) ?? "0", net: sumDecimalStrings(group.map((t) => t.net)) ?? "0",
    });
    group = [];
  };
  for (const trade of trades) {
    if (group.length > 0 && group[0]!.day !== trade.day) close();
    group.push(trade);
    rows.push({ kind: "trade", key: trade.key, trade });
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

/** One CSV cell. Text that a spreadsheet would run as a formula gets a leading apostrophe; numbers are left alone. */
export function csvCell(value: string, numeric = false): string {
  const safe = !numeric && /^[=+\-@\t\r]/.test(value) ? `'${value}` : value;
  return /[",\r\n]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe;
}

export const CSV_HEADER = ["Day (IST)", "Symbol", "Side", "Qty", "Entry time (UTC)", "Entry price", "Exit time (UTC)", "Exit price", "Gross P&L", "Costs", "Net P&L", "Exit reason", "Tags", "Note"];

/** Trade rows only, API strings as they are, so a spreadsheet sums them exactly. CRLF endings and a BOM for Excel. */
export function tradesToCsv(trades: Trade[], notes: NotesMap): string {
  const lines = [CSV_HEADER.map((h) => csvCell(h)).join(",")];
  for (const t of trades) {
    const n = notes[t.key];
    lines.push([
      csvCell(t.day), csvCell(t.symbol), csvCell(t.direction), csvCell(String(t.qty), true), csvCell(t.entryTs), csvCell(t.entryPrice, true), csvCell(t.exitTs),
      csvCell(t.exitPrice, true), csvCell(t.gross, true), csvCell(t.costs, true), csvCell(t.net, true), csvCell(t.exitReason), csvCell((n?.tags ?? []).join("; ")), csvCell(n?.note ?? ""),
    ].join(","));
  }
  return `\uFEFF${lines.join("\r\n")}\r\n`;
}

export function csvFileName(accountName: string, from: string, to: string): string {
  const safe = accountName.replace(/[^A-Za-z0-9_-]+/g, "-").replace(/^-+|-+$/g, "") || "account";
  return `journal-${safe}-${from || "start"}-${to || "today"}.csv`;
}

/** Runs fn over items with at most `limit` calls in flight, keeping the input order. */
export async function mapLimit<T, R>(items: T[], limit: number, fn: (item: T) => Promise<R>, onDone?: (done: number) => void): Promise<R[]> {
  const out = new Array<R>(items.length);
  let next = 0;
  let done = 0;
  async function worker(): Promise<void> {
    while (next < items.length) {
      const index = next++;
      out[index] = await fn(items[index] as T);
      done += 1;
      onDone?.(done);
    }
  }
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, worker));
  return out;
}
