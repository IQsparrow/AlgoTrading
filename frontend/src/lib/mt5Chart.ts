import { MT5_TIMEFRAMES, type Mt5Candles, type Mt5CandleRow, type Mt5Timeframe } from "../api/mt5";
import type { Bar } from "./candles";
import { isIndicatorName, type IndicatorSpec, MAX_INDICATORS } from "./mt5Indicators";
import { midText } from "./mt5Market";
import type { UTCTimestamp } from "lightweight-charts";

/** Chart helpers for broker symbols (docs/29 section 11). Prices stay text; numbers are for drawing only. */

export const TF_SECONDS: Record<Mt5Timeframe, number> = { M1: 60, M5: 300, M15: 900, M30: 1800, H1: 3600, H4: 14400, D1: 86400 };

export function isMt5Timeframe(value: unknown): value is Mt5Timeframe {
  return typeof value === "string" && (MT5_TIMEFRAMES as readonly string[]).includes(value);
}

/** About this many bars are asked for when a chart first needs history. */
export const TARGET_BARS = 1500;
/** The server refuses a history request over this many bars (docs/29 section 10.3). */
export const MAX_REQUEST_BARS = 200_000;

/** Seconds of history that make about TARGET_BARS bars. */
export function defaultSpanSeconds(tf: Mt5Timeframe): number {
  return TF_SECONDS[tf] * TARGET_BARS;
}

/** Start of the bar that holds `timeSec`. Bars follow the broker's clock, so the server offset is applied. */
export function barStart(timeSec: number, tf: Mt5Timeframe, serverOffsetSeconds: number): number {
  const length = TF_SECONDS[tf];
  return Math.floor((timeSec + serverOffsetSeconds) / length) * length - serverOffsetSeconds;
}

const pad = (n: number): string => String(n).padStart(2, "0");

/** An epoch second as a UTC ISO string with a Z, as the history and candle routes want it. */
export function isoSeconds(timeSec: number): string {
  const d = new Date(timeSec * 1000);
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}T${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())}Z`;
}

export function candleToBar(row: Mt5CandleRow): Bar {
  const ms = Date.parse(row.time);
  if (Number.isNaN(ms)) throw new Error(`invalid timestamp: ${row.time}`);
  return {
    time: Math.floor(ms / 1000) as UTCTimestamp,
    open: Number(row.open),
    high: Number(row.high),
    low: Number(row.low),
    close: Number(row.close),
    volume: Number(row.volume),
    closeText: row.close,
    texts: { open: row.open, high: row.high, low: row.low, close: row.close },
  };
}

/** Candle rows to bars, ascending and unique by time. */
export function candlesToBars(candles: Pick<Mt5Candles, "items">): Bar[] {
  const byTime = new Map<number, Bar>();
  for (const row of candles.items) {
    const bar = candleToBar(row);
    byTime.set(bar.time, bar);
  }
  return [...byTime.values()].sort((a, b) => a.time - b.time);
}

/** Bars whose whole period has passed. Stored bars always are; this guards anything else that reaches the chart. */
export function closedOnly(bars: Bar[], tf: Mt5Timeframe, nowSec: number): Bar[] {
  return bars.filter((b) => b.time + TF_SECONDS[tf] <= nowSec && b.forming !== true);
}

/**
 * The candle being formed from live quotes, for display only. It opens at the previous closed bar's
 * close when that bar is the one just before, otherwise at the first price seen. It is flagged
 * `forming` and is never given to an indicator or stored.
 */
export function updateForming(
  previous: Bar | null,
  tf: Mt5Timeframe,
  bid: string,
  ask: string,
  quoteTimeMs: number,
  lastClosed: Bar | null,
  serverOffsetSeconds: number,
): Bar | null {
  const mid = midText(bid, ask);
  if (mid === null) return null;
  const price = Number(mid);
  if (!Number.isFinite(price)) return null;
  const start = barStart(Math.floor(quoteTimeMs / 1000), tf, serverOffsetSeconds);
  if (previous && previous.time === start) {
    return { ...previous, high: Math.max(previous.high, price), low: Math.min(previous.low, price), close: price, closeText: mid };
  }
  const continues = lastClosed !== null && lastClosed.time + TF_SECONDS[tf] === start;
  const open = continues && lastClosed ? lastClosed.close : price;
  return {
    time: start as UTCTimestamp,
    open,
    high: Math.max(open, price),
    low: Math.min(open, price),
    close: price,
    volume: 0,
    closeText: mid,
    forming: true,
  };
}

// ---------------------------------------------------------------- the chart's address

export interface ChartRoute {
  connection: string;
  symbol: string;
  timeframe: Mt5Timeframe;
  /** Trendline Breaker settings to show (see lib/mt5Tlb.ts), so a bot can open its chart with its own model. */
  tlb?: string;
}

export const CHART_HASH = "#/mt5/chart";

/** The hash of a chart address: connection, symbol and timeframe, so a tab can be reloaded or bookmarked. */
export function chartHash(route: ChartRoute): string {
  const query = new URLSearchParams({ c: route.connection, s: route.symbol, tf: route.timeframe });
  if (route.tlb) query.set("tlb", route.tlb);
  return `${CHART_HASH}?${query.toString()}`;
}

/** The full address, for a new browser tab. */
export function chartHref(route: ChartRoute, origin: string = window.location.origin): string {
  return `${origin}/${chartHash(route)}`;
}

/** What a hash holds: the connection and symbol, and the timeframe when it was given. */
export interface ParsedRoute {
  connection: string;
  symbol: string;
  timeframe: Mt5Timeframe | null;
  tlb?: string | null;
}

/** The route in a hash, or null when the hash is not a chart address. */
export function parseChartHash(hash: string): ParsedRoute | null {
  if (!hash.startsWith(`${CHART_HASH}?`) && hash !== CHART_HASH) return null;
  const query = new URLSearchParams(hash.slice(CHART_HASH.length + 1));
  const connection = query.get("c") ?? "";
  const symbol = query.get("s") ?? "";
  const tf = query.get("tf");
  if (connection === "" || connection.length > 64) return null;
  const tlb = query.get("tlb");
  return { connection, symbol: symbol.length > 64 ? "" : symbol, timeframe: isMt5Timeframe(tf) ? tf : null, ...(tlb !== null && tlb.length <= 80 ? { tlb } : {}) };
}

// ---------------------------------------------------------------- what is saved per user

export const LAYOUT_VERSION = 1;

/** One chart slot of the workspace: its own symbol and timeframe. */
export interface PaneSetting {
  symbol: string;
  timeframe: Mt5Timeframe;
}

export interface WorkspaceLayout {
  /** The first chart's timeframe (kept for layouts saved before several charts existed). */
  timeframe: Mt5Timeframe;
  indicators: IndicatorSpec[];
  /** Whether the account panel under the chart is open. */
  accountOpen: boolean;
  /** Whether the watch strip is shown. */
  watchOpen: boolean;
  /** How many charts are shown (1, 2 or 4) and which one is active. */
  count: 1 | 2 | 4;
  active: number;
  syncCrosshair: boolean;
  /** Settings of the four slots; slot 0 follows `timeframe`. */
  panes: PaneSetting[];
}

export const PANE_TIMEFRAMES: Mt5Timeframe[] = ["H1", "M15", "H4", "D1"];

export const DEFAULT_LAYOUT: WorkspaceLayout = {
  timeframe: "H1", indicators: [], accountOpen: false, watchOpen: true, count: 1, active: 0, syncCrosshair: false,
  panes: PANE_TIMEFRAMES.map((timeframe) => ({ symbol: "", timeframe })),
};

function readPanes(value: unknown, first: Mt5Timeframe): PaneSetting[] {
  const saved = Array.isArray(value) ? value : [];
  return PANE_TIMEFRAMES.map((fallback, i) => {
    const p = saved[i] as Partial<PaneSetting> | undefined;
    const symbol = typeof p?.symbol === "string" && p.symbol.length <= 64 ? p.symbol : "";
    return { symbol, timeframe: i === 0 ? first : isMt5Timeframe(p?.timeframe) ? p.timeframe : fallback };
  });
}

/** Saved in this browser for this user and connection; never a pairing token. */
export const layoutKey = (userId: string, connectionId: string): string => `algo.mt5Layout.v${LAYOUT_VERSION}.${userId}.${connectionId}`;
export const lastConnectionKey = (userId: string): string => `algo.mt5LastConnection.v1.${userId}`;
/** Drawings are kept per user, connection, symbol and timeframe (the existing drawings store takes this as its instrument id). */
export const drawingScope = (userId: string, connectionId: string, symbol: string): string => `mt5.${userId}.${connectionId}.${symbol}`;

function isSpec(value: unknown): value is IndicatorSpec {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  if (typeof v.id !== "string" || v.id === "" || !isIndicatorName(v.name) || typeof v.visible !== "boolean") return false;
  if (typeof v.params !== "object" || v.params === null) return false;
  return Object.values(v.params).every((n) => typeof n === "number" && Number.isFinite(n));
}

/** Another version, broken JSON or a foreign shape reads as the default layout; a bad indicator is dropped. */
export function loadLayout(storage: Pick<Storage, "getItem">, key: string): WorkspaceLayout {
  const raw = storage.getItem(key);
  if (raw === null) return DEFAULT_LAYOUT;
  try {
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) return DEFAULT_LAYOUT;
    const p = parsed as Record<string, unknown>;
    if (p.version !== LAYOUT_VERSION) return DEFAULT_LAYOUT;
    const timeframe = isMt5Timeframe(p.timeframe) ? p.timeframe : DEFAULT_LAYOUT.timeframe;
    const count = p.count === 2 || p.count === 4 ? p.count : 1;
    return {
      timeframe,
      indicators: Array.isArray(p.indicators) ? p.indicators.filter(isSpec).slice(0, MAX_INDICATORS) : [],
      accountOpen: p.accountOpen === true,
      watchOpen: p.watchOpen !== false,
      count,
      active: typeof p.active === "number" && Number.isInteger(p.active) && p.active >= 0 && p.active < count ? p.active : 0,
      syncCrosshair: p.syncCrosshair === true,
      panes: readPanes(p.panes, timeframe),
    };
  } catch {
    return DEFAULT_LAYOUT;
  }
}

/** Returns false when the browser refuses the write. */
export function saveLayout(storage: Pick<Storage, "setItem">, key: string, layout: WorkspaceLayout): boolean {
  try {
    storage.setItem(key, JSON.stringify({ version: LAYOUT_VERSION, ...layout }));
    return true;
  } catch {
    return false;
  }
}
