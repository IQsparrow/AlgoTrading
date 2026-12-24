import type { UTCTimestamp } from "lightweight-charts";
import type { FxBacktestOptions, FxCandleRow, FxCostFields, FxMarket, FxPair } from "../api/fx";
import { formatMoney } from "./format";

/** Pure helpers for the Forex workspace. Prices and money stay strings; BigInt does the maths. */

export const FX_SYNTHETIC = "fx_synthetic";
export const FX_NOTICE = "Simulation only. No orders are sent to any broker.";

const NUMBER_RE = /^\d+(\.\d+)?$/;
const SIGNED_RE = /^-?\d+(\.\d+)?$/;
const CURRENCY_RE = /^[A-Z]{3}$/;

interface Scaled {
  units: bigint;
  scale: number;
}

function parse(value: string): Scaled | null {
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(value.trim());
  if (!match) return null;
  const fraction = match[3] ?? "";
  const units = BigInt(match[2] + fraction);
  return { units: match[1] === "-" ? -units : units, scale: fraction.length };
}

function rescale(value: Scaled, scale: number): bigint {
  return value.units * 10n ** BigInt(scale - value.scale);
}

function show(units: bigint, scale: number): string {
  const negative = units < 0n;
  const digits = (negative ? -units : units).toString().padStart(scale + 1, "0");
  const text = scale === 0 ? digits : `${digits.slice(0, -scale)}.${digits.slice(-scale)}`;
  return negative ? `-${text}` : text;
}

export function isSynthetic(source: string): boolean {
  return source === FX_SYNTHETIC;
}

/** What the data label says for a pair's source. */
export function sourceLabel(source: string): string {
  if (source === FX_SYNTHETIC) return "SYNTHETIC";
  if (source === "fx_csv") return "CSV";
  return "No data yet";
}

/** A price to the pair's quoted decimals. */
export function formatPrice(value: string | null, precision: number): string {
  return value === null ? "--" : formatMoney(value, precision);
}

export interface Quote {
  bid: string;
  ask: string;
  /** The spread in pips, one decimal. */
  spreadPips: string;
}

/** Bid and ask around a mid price: mid minus and plus half the spread. Exact string maths. */
export function quoteFrom(mid: string, spread: string | null, pipSize: string): Quote | null {
  const m = parse(mid);
  const s = parse(spread ?? "");
  const pip = parse(pipSize);
  if (!m || !s || !pip || pip.units <= 0n || s.units < 0n) return null;
  const scale = Math.max(m.scale, s.scale) + 1; // one more digit holds the half
  const half = rescale(s, scale) / 2n;
  const middle = rescale(m, scale);
  const pipScale = Math.max(s.scale, pip.scale);
  const tenths = (rescale(s, pipScale) * 10n) / rescale(pip, pipScale);
  return { bid: show(middle - half, scale), ask: show(middle + half, scale), spreadPips: show(tenths, 1) };
}

export interface FxBar {
  time: UTCTimestamp;
  open: number;
  high: number;
  low: number;
  close: number;
}

/** Chart bars, ascending and unique by time. Numbers are for drawing only. */
export function toFxBars(rows: FxCandleRow[]): FxBar[] {
  const byTime = new Map<number, FxBar>();
  for (const row of rows) {
    const ms = Date.parse(row[0]);
    if (Number.isNaN(ms)) continue;
    const time = Math.floor(ms / 1000) as UTCTimestamp;
    byTime.set(time, { time, open: Number(row[1]), high: Number(row[2]), low: Number(row[3]), close: Number(row[4]) });
  }
  return [...byTime.values()].sort((a, b) => a.time - b.time);
}

/** The newest row's mid close and spread, or null with no rows. */
export function lastQuote(rows: FxCandleRow[], pipSize: string): (Quote & { mid: string; ts: string }) | null {
  let newest: FxCandleRow | null = null;
  for (const row of rows) if (newest === null || row[0] > newest[0]) newest = row;
  if (newest === null) return null;
  const quote = quoteFrom(newest[4], newest[8], pipSize);
  return quote ? { ...quote, mid: newest[4], ts: newest[0] } : null;
}

const SESSION_NAMES: Record<string, string> = { sydney: "Sydney", tokyo: "Tokyo", london: "London", new_york: "New York" };

export function sessionNames(sessions: string[]): string {
  return sessions.map((s) => SESSION_NAMES[s] ?? s).join(" · ");
}

const whenFormat = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Asia/Kolkata", weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});

/** Top-bar text for the Forex market, with the next change in IST. */
export function fxMarketText(market: FxMarket | null, failed: boolean): { tone: "green" | "grey" | "red"; text: string } {
  if (failed) return { tone: "red", text: "Forex status unavailable" };
  if (market === null) return { tone: "grey", text: "Forex ..." };
  const change = market.is_open ? market.closes_at : market.opens_at;
  const when = change !== null && !Number.isNaN(Date.parse(change)) ? ` ${whenFormat.format(new Date(change))} IST` : "";
  if (market.is_open) {
    const names = sessionNames(market.sessions);
    return { tone: "green", text: `Forex open${names ? ` · ${names}` : ""}${when ? ` · closes${when}` : ""}` };
  }
  return { tone: "grey", text: `Forex closed${when ? ` · opens${when}` : ""}` };
}

export type Problems = Record<string, string>;

function need(problems: Problems, key: string, value: string, label: string, opts: { positive?: boolean; optional?: boolean; signed?: boolean } = {}) {
  const text = value.trim();
  if (text === "") {
    if (!opts.optional) problems[key] = `${label} is required.`;
    return;
  }
  if (!(opts.signed ? SIGNED_RE : NUMBER_RE).test(text)) {
    problems[key] = opts.signed ? `${label} must be a number.` : `${label} must be a number, 0 or more.`;
    return;
  }
  if (opts.positive && /^0+(\.0+)?$/.test(text)) problems[key] = `${label} must be more than 0.`;
}

function needCurrency(problems: Problems, key: string, value: string) {
  if (!CURRENCY_RE.test(value.trim())) problems[key] = "Use a 3-letter currency code, for example USD or INR.";
}

export interface SizeForm {
  equity: string;
  riskPercent: string;
  stopPips: string;
  currency: string;
  leverage: string;
  maxLots: string;
}

export function sizeProblems(form: SizeForm): Problems {
  const problems: Problems = {};
  need(problems, "equity", form.equity, "Account equity", { positive: true });
  need(problems, "riskPercent", form.riskPercent, "Risk percent", { positive: true });
  need(problems, "stopPips", form.stopPips, "Stop distance", { positive: true });
  need(problems, "leverage", form.leverage, "Leverage", { positive: true, optional: true });
  need(problems, "maxLots", form.maxLots, "Largest size", { positive: true, optional: true });
  needCurrency(problems, "currency", form.currency);
  if (!problems.riskPercent && Number(form.riskPercent) > 100) problems.riskPercent = "Risk percent cannot be more than 100.";
  return problems;
}

export interface CostForm {
  spreadPips: string;
  slippagePips: string;
  commission: string;
  commissionCurrency: string;
  swapLong: string;
  swapShort: string;
  maxSpreadPips: string;
}

export const EMPTY_COSTS: CostForm = {
  spreadPips: "", slippagePips: "", commission: "", commissionCurrency: "USD", swapLong: "", swapShort: "", maxSpreadPips: "",
};

export function costProblems(form: CostForm): Problems {
  const problems: Problems = {};
  need(problems, "spreadPips", form.spreadPips, "Spread", { optional: true });
  need(problems, "slippagePips", form.slippagePips, "Slippage", { optional: true });
  need(problems, "commission", form.commission, "Commission", { optional: true });
  need(problems, "swapLong", form.swapLong, "Swap long", { optional: true, signed: true });
  need(problems, "swapShort", form.swapShort, "Swap short", { optional: true, signed: true });
  need(problems, "maxSpreadPips", form.maxSpreadPips, "Spread limit", { optional: true });
  if (form.commission.trim() !== "") needCurrency(problems, "commissionCurrency", form.commissionCurrency);
  return problems;
}

/** Only the fields the user filled in are sent; the rest keep the simulation defaults. */
export function costFields(form: CostForm): FxCostFields {
  const out: FxCostFields = {};
  const put = (key: keyof FxCostFields, value: string) => {
    if (value.trim() !== "") out[key] = value.trim();
  };
  put("spread_pips", form.spreadPips);
  put("slippage_pips", form.slippagePips);
  put("commission_per_lot", form.commission);
  put("swap_long_pips", form.swapLong);
  put("swap_short_pips", form.swapShort);
  put("max_spread_pips", form.maxSpreadPips);
  if (out.commission_per_lot !== undefined) out.commission_currency = form.commissionCurrency.trim();
  return out;
}

export interface RunForm {
  versionId: string;
  pairId: string;
  fromDate: string;
  toDate: string;
  capital: string;
  currency: string;
  leverage: string;
  maxLots: string;
  flatten: boolean;
}

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

export function runProblems(form: RunForm): Problems {
  const problems: Problems = {};
  if (form.versionId === "") problems.versionId = "Choose a strategy version.";
  if (form.pairId === "") problems.pairId = "Choose a pair.";
  if (!DATE_RE.test(form.fromDate) || Number.isNaN(Date.parse(form.fromDate))) problems.fromDate = "Enter the date as YYYY-MM-DD.";
  if (!DATE_RE.test(form.toDate) || Number.isNaN(Date.parse(form.toDate))) problems.toDate = "Enter the date as YYYY-MM-DD.";
  if (!problems.fromDate && !problems.toDate && form.fromDate > form.toDate) problems.toDate = "The end date must not be before the start date.";
  need(problems, "capital", form.capital, "Starting capital", { positive: true });
  if (!problems.capital && !/^\d{1,15}(\.\d{1,2})?$/.test(form.capital.trim())) problems.capital = "Use at most 2 decimals.";
  need(problems, "leverage", form.leverage, "Leverage", { positive: true });
  if (!problems.leverage && (Number(form.leverage) < 1 || Number(form.leverage) > 500)) problems.leverage = "Leverage must be between 1 and 500.";
  need(problems, "maxLots", form.maxLots, "Largest size", { positive: true, optional: true });
  needCurrency(problems, "currency", form.currency);
  return problems;
}

/** Forex days are whole UTC days: from 00:00 on the first to 23:59:59 on the last. */
export function utcRange(fromDate: string, toDate: string): { from_ts: string; to_ts: string } {
  return { from_ts: `${fromDate}T00:00:00Z`, to_ts: `${toDate}T23:59:59Z` };
}

/** A broker symbol brings its own spread (stored on each bar) and swap (its settings), so those two are never sent for it. */
export function runOptions(form: RunForm, costs: CostForm, broker = false): FxBacktestOptions {
  const options: FxBacktestOptions = {
    account_currency: form.currency.trim(),
    leverage: form.leverage.trim(),
    flatten_before_weekend: form.flatten,
    cost_model: costFields(broker ? { ...costs, spreadPips: "", swapLong: "", swapShort: "" } : costs),
  };
  if (form.maxLots.trim() !== "") options.max_lots = form.maxLots.trim();
  return options;
}

/** The strategy's stored timeframe as the bridge names it, for "load M15 history" messages. */
export const BRIDGE_TIMEFRAME: Record<string, string> = { "1m": "M1", "5m": "M5", "15m": "M15", "30m": "M30", "60m": "H1", "240m": "H4", "1d": "D1" };

/** The backtest allows at most this much leverage; an account may have more. */
export const MAX_BACKTEST_LEVERAGE = 500;

/** The account's leverage as the form's starting value, never above what a backtest allows. */
export function accountLeverage(leverage: number): string {
  return String(Math.min(leverage, MAX_BACKTEST_LEVERAGE));
}

export interface FxCostRow {
  key: string;
  label: string;
  value: string;
  note: string;
}

const COST_ROWS: [string, string, string][] = [
  ["commission", "Commission", "charged"],
  ["swap", "Swap", "charged; negative is a credit"],
  ["total", "Charged on top of fills", "equals total costs in the metrics"],
  ["spread", "Spread", "included in the fill prices"],
  ["slippage", "Slippage", "included in the fill prices"],
  ["total_with_spread", "All costs", "charged plus included"],
];

export function fxCostRows(costs: Record<string, string>): FxCostRow[] {
  return COST_ROWS.filter(([key]) => key in costs).map(([key, label, note]) => ({ key, label, value: costs[key], note }));
}

/** "USD 1,234.50": Forex money always names its currency, never a rupee sign by default. */
export function money(value: string | number | null | undefined, currency: string): string {
  if (value === null || value === undefined) return "--";
  return `${currency} ${formatMoney(String(value))}`;
}

export function pairLabel(pair: FxPair): string {
  return `${pair.symbol} · ${pair.name}`;
}

export type ChartZone = "UTC" | "IST";

export const ZONE_NOTE: Record<ChartZone, string> = {
  UTC: "Time axis: UTC",
  IST: "Time axis: IST (UTC+05:30)",
};

const ZONE_ID: Record<ChartZone, string> = { UTC: "UTC", IST: "Asia/Kolkata" };
const zoneFormats = new Map<string, Intl.DateTimeFormat>();

function zoneFormat(zone: ChartZone, kind: "time" | "date" | "full"): Intl.DateTimeFormat {
  const key = `${zone}:${kind}`;
  let format = zoneFormats.get(key);
  if (!format) {
    const parts: Intl.DateTimeFormatOptions =
      kind === "time" ? { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }
        : kind === "date" ? { day: "2-digit", month: "short" }
          : { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" };
    format = new Intl.DateTimeFormat("en-GB", { timeZone: ZONE_ID[zone], ...parts });
    zoneFormats.set(key, format);
  }
  return format;
}

/** A chart time (UTC seconds) as text in the chosen zone: "time" HH:MM, "date" DD Mon, "full" date and time. */
export function formatChartTime(seconds: number, zone: ChartZone, kind: "time" | "date" | "full" = "full"): string {
  return zoneFormat(zone, kind).format(new Date(seconds * 1000));
}

/** The replay cursor row's time in seconds, or null with no rows. */
export function cursorSeconds(rows: FxCandleRow[]): number | null {
  const last = rows[rows.length - 1];
  const ms = last ? Date.parse(last[0]) : NaN;
  return Number.isNaN(ms) ? null : Math.floor(ms / 1000);
}

/** Rows at or before the cursor (UTC seconds). Replay never draws or quotes a later bar. */
export function rowsUpTo(rows: FxCandleRow[], cursor: number): FxCandleRow[] {
  return rows.filter((row) => {
    const ms = Date.parse(row[0]);
    return !Number.isNaN(ms) && Math.floor(ms / 1000) <= cursor;
  });
}

/** Rows plus new rows, ascending and unique by time. */
export function mergeRows(rows: FxCandleRow[], more: FxCandleRow[]): FxCandleRow[] {
  const byTime = new Map<number, FxCandleRow>();
  for (const row of [...rows, ...more]) {
    const ms = Date.parse(row[0]);
    if (!Number.isNaN(ms)) byTime.set(ms, row);
  }
  return [...byTime.entries()].sort((a, b) => a[0] - b[0]).map((e) => e[1]);
}
