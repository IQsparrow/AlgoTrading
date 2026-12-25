import { apiRequest } from "./client";
import { replayPath } from "./orderflowReplay";

/** The OrderFlow development feed (docs/orderflow/API_DESIGN.md). Prices and quantities are text. */
export type FeedStatus = "STOPPED" | "CONNECTING" | "RESYNCING" | "GAP_DETECTED" | "VALID" | "STALE" | "DISCONNECTED";
export type FeedSourceId = "binance" | "mock";

export interface FeedLevel { price: string; qty: string; cumulative: string }

export interface FeedBar {
  time: string;
  /** Null in a bar without a trade. */
  open: string | null;
  high: string | null;
  low: string | null;
  close: string | null;
  volume: string;
  /** False when trades are missing in the bar or the feed did not cover all of it. */
  complete: boolean;
  forming: boolean;
  /** False when trades are missing since the CVD's own starting point. */
  cvd_complete: boolean;
  buy: string;
  sell: string;
  delta: string;
  delta_percent: string | null;
  cvd: string;
  trades: number;
}

export interface FeedTrade { trade_id: number; time: string; price: string; qty: string; side: "BUY" | "SELL"; source_event: string }

/** Above the 99th percentile (`threshold`) of the 2,000 trades before it. `value` is in the quote asset. */
export interface LargeTrade extends FeedTrade { threshold: string; value: string }

export type CvdReset = "session" | "rolling" | "start";
export const FLOW_INTERVALS = ["1s", "5s", "15s", "30s", "1m", "3m", "5m", "15m", "30m", "1h"] as const;
export type FlowInterval = (typeof FLOW_INTERVALS)[number];

export interface DeltaSeries {
  instrument_id: string;
  interval: FlowInterval;
  cvd_reset: CvdReset;
  window_minutes: number | null;
  since: string | null;
  missing_trades: number;
  bars: FeedBar[];
}

export interface FeedInstrument {
  instrument_id: string;
  venue: string;
  symbol: string;
  instrument_type: string;
  base_asset: string;
  quote_asset: string;
  tick_size: string;
  step_size: string;
  data_source: string;
  simulated: boolean;
}

export interface FeedHealth {
  started_at: string;
  last_event_at: string | null;
  last_event_age_ms: number | null;
  latency_ms_p50: number | null;
  latency_ms_p95: number | null;
  messages: number;
  updates_applied: number;
  updates_ignored: number;
  sequence_gaps: number;
  crossed_books: number;
  snapshots: number;
  reconnects: number;
  invalid_messages: number;
  /** Times the book was compared with the venue's own, and times it differed (and was corrected). */
  book_checks: number;
  book_mismatches: number;
  last_check_at: string | null;
  quality_events: number;
  recording: boolean;
}

/** One fault of the feed. `lost`: trades that never arrived and cannot be fetched back. */
export interface FeedEvent {
  number: number;
  kind: string;
  detail: string;
  state: "open" | "repaired" | "lost";
  started_at: string;
  ended_at: string | null;
  seconds: number;
  from_id: number | null;
  to_id: number | null;
  repeats: number;
}

export interface FeedSource {
  id: FeedSourceId;
  label: string;
  simulated: boolean;
  /** Why the list could not be read; an older list may still be there. */
  error: string;
  instruments: (FeedInstrument & { running: boolean })[];
}

export interface OrderFlowFeed {
  enabled: boolean;
  running: boolean;
  source: FeedSourceId | null;
  sources: { id: FeedSourceId; label: string; simulated: boolean }[];
  status: FeedStatus;
  /** True only for a proven, current book. Nothing else may feed a signal. */
  usable: boolean;
  reason: string;
  instrument: FeedInstrument | null;
  available: string[];
  book: {
    best_bid: string | null;
    best_ask: string | null;
    spread: string | null;
    mid: string | null;
    bids: FeedLevel[];
    asks: FeedLevel[];
    levels_held: { bids: number; asks: number };
    /** Prices outside this range are unknown, not empty. Null: that side is complete. */
    known_from: string | null;
    known_to: string | null;
  } | null;
  flow: {
    since: string | null;
    buy: string;
    sell: string;
    cvd: string;
    delta_percent: string | null;
    trades: number;
    complete: boolean;
    missing_trades: number;
    interruptions: number;
    duplicates: number;
    bars: FeedBar[];
    recent: FeedTrade[];
  } | null;
  /** The latest faults, newest first. */
  quality: FeedEvent[];
  health: FeedHealth | null;
}

const BASE = "/api/v1/orderflow/feed";

export const getOrderFlowFeed = (signal?: AbortSignal) => apiRequest<OrderFlowFeed>(`${BASE}?depth=10`, { signal });

export const getOrderFlowInstruments = (signal?: AbortSignal) =>
  apiRequest<{ sources: FeedSource[] }>("/api/v1/orderflow/instruments", { signal }).then((body) => body.sources);

/** Without a symbol the source's first choice is used. */
export const startOrderFlowFeed = (source: FeedSourceId, symbol: string | null) =>
  apiRequest<OrderFlowFeed>(`${BASE}/start`, { method: "POST", body: JSON.stringify({ source, symbol }) });

export const stopOrderFlowFeed = () => apiRequest<OrderFlowFeed>(`${BASE}/stop`, { method: "POST" });

/** Where the figures of a contract are read: from the live feed, or from a replay. */
export const figures = (instrumentId: string, replay?: string) => (replay === undefined ? `/api/v1/orderflow/instruments/${encodeURIComponent(instrumentId)}` : replayPath(replay));

export function getDelta(instrumentId: string, query: { interval: FlowInterval; cvd: CvdReset; windowMinutes: number }, signal?: AbortSignal, replay?: string) {
  const params = new URLSearchParams({ interval: query.interval, cvd: query.cvd, limit: "200" });
  if (query.cvd === "rolling") params.set("window_minutes", String(query.windowMinutes));
  return apiRequest<DeltaSeries>(`${figures(instrumentId, replay)}/delta?${params.toString()}`, { signal });
}

export const getLargeTrades = (instrumentId: string, signal?: AbortSignal, replay?: string) =>
  apiRequest<{ trades: LargeTrade[] }>(`${figures(instrumentId, replay)}/trades?large=true&limit=50`, { signal }).then((body) => body.trades);

export const PROFILE_INTERVALS = ["1m", "3m", "5m", "15m", "30m", "1h"] as const;
export type ProfileInterval = (typeof PROFILE_INTERVALS)[number];

/** Volume at each price over a stretch of time (OF-801). Prices are the lowest of their row; `vah` is the highest price of the value area. */
export interface FlowProfile {
  from: string;
  to: string;
  row: string;
  /** False when trades of this stretch are missing or were not recorded. */
  complete: boolean;
  volume: string;
  buy: string;
  sell: string;
  trades: number;
  high: string | null;
  low: string | null;
  close: string | null;
  vwap: string | null;
  poc: string | null;
  value_percent: number;
  val: string | null;
  vah: string | null;
  rows: { price: string; buy: string; sell: string }[];
}

/** One bar with each figure as it was known at its end. A quiet bar has no prices. */
export interface FlowIndicatorBar {
  time: string;
  open: string | null;
  high: string | null;
  low: string | null;
  close: string | null;
  volume: string;
  complete: boolean;
  forming: boolean;
  /** Since 00:00 UTC, the exchange's day. */
  vwap: string | null;
  poc: string | null;
  session_complete: boolean;
  /** VWAP since the anchor. */
  anchored: string | null;
  anchored_complete: boolean;
}

export interface FlowIndicators { interval: ProfileInterval; row: string; anchor: string | null; bars: FlowIndicatorBar[] }

/** Without a range: today, from 00:00 UTC. */
export function getVolumeProfile(instrumentId: string, choice: { row: number; from?: string | null; to?: string | null }, signal?: AbortSignal, replay?: string) {
  const query = new URLSearchParams({ row: String(choice.row) });
  if (choice.from) query.set("from", choice.from);
  if (choice.to) query.set("to", choice.to);
  return apiRequest<FlowProfile>(`${figures(instrumentId, replay)}/volume-profile?${query}`, { signal });
}

export function getIndicators(instrumentId: string, choice: { interval: ProfileInterval; row: number; anchor: string | null }, signal?: AbortSignal, replay?: string) {
  const query = new URLSearchParams({ interval: choice.interval, row: String(choice.row), limit: "500" });
  if (choice.anchor !== null) query.set("anchor", choice.anchor);
  return apiRequest<FlowIndicators>(`${figures(instrumentId, replay)}/indicators?${query}`, { signal });
}
