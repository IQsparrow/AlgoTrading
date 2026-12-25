import type { ChainRow, OptionChain } from "../api/types";
import { compareDecimals, formatMoney, formatPercent } from "./format";
import { LIVE_POLL_MS } from "./live";

export type ChainMode = "asof" | "live";

/** The underlying the chain opens on. It is one of the offline sample names, so the as-of chain works for it. */
export const DEFAULT_UNDERLYING = "NIFTY";

export interface StrikeRow {
  strike: string;
  ce: ChainRow | null;
  pe: ChainRow | null;
  isAtm: boolean;
}

/** Live mode polls like the live panel (every 3 s); the as-of chain is a fixed snapshot. */
export function chainPollMs(mode: ChainMode): number | null {
  return mode === "live" ? LIVE_POLL_MS : null;
}

/** One row per strike, ascending, with the CE and PE sides and the ATM row flagged. */
export function groupByStrike(rows: ChainRow[], atmStrike: string): StrikeRow[] {
  const byStrike = new Map<string, StrikeRow>();
  for (const row of rows) {
    const entry = byStrike.get(row.strike) ?? {
      strike: row.strike,
      ce: null,
      pe: null,
      isAtm: Number(row.strike) === Number(atmStrike),
    };
    if (row.right === "CE") {
      entry.ce = row;
    } else {
      entry.pe = row;
    }
    byStrike.set(row.strike, entry);
  }
  return Array.from(byStrike.values()).sort((a, b) => Number(a.strike) - Number(b.strike));
}

/** A table cell: the exact decimal grouped for display, or "--" when there is none. */
export function cell(value: string | null | undefined, digits = 2): string {
  if (value === null || value === undefined || value === "") {
    return "--";
  }
  return formatMoney(value, digits);
}

/** IV is stored as a fraction (0.15); the table shows a percent. */
export function ivCell(value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") {
    return "--";
  }
  return formatPercent(value, 1);
}

/** OI is a whole number of contracts; show it without decimals. */
export function oiCell(value: string | null | undefined): string {
  return cell(value, 0);
}

/** SYNTHETIC for generated data, REAL for anything stored from a real source. */
export function dataSourceLabel(source: string): "SYNTHETIC" | "REAL" {
  return ["synthetic", "fx_synthetic"].includes(source.toLowerCase()) ? "SYNTHETIC" : "REAL";
}

export function ivSourceLabel(chain: Pick<OptionChain, "iv_source">): string {
  return chain.iv_source === "market" ? "market" : "assumed";
}

/** Why a live row has no IV: no quote, or one that fails the fill rules. */
export function rowNote(row: ChainRow | null): string {
  if (row === null) {
    return "";
  }
  if (row.usable === undefined || row.usable) {
    return "";
  }
  return row.bid === null && row.ask === null ? "no quote" : "quote not usable";
}

/** Today's date in IST as YYYY-MM-DD, whatever the browser's time zone. */
export function todayIst(now: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(now);
}

/** The as-of date offered first: today, but never after the expiry. */
export function defaultAsOf(expiry: string, today: string): string {
  return today <= expiry ? today : expiry;
}

/** The expiry offered first: the nearest one not before today, else the last one listed. */
export function defaultExpiry(expiries: string[], today: string): string {
  if (expiries.length === 0) {
    return "";
  }
  return expiries.find((day) => day >= today) ?? expiries[expiries.length - 1] ?? "";
}

/** A call is in the money below the spot, a put above it; the ATM strike is neither. */
export function isItm(right: "CE" | "PE", strike: string, spot: string): boolean {
  const order = compareDecimals(strike, spot);
  return right === "CE" ? order === -1 : order === 1;
}
