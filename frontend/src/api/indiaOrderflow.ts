import type { HeatColumn, HeatPart } from "../lib/flowHeatmap";
import { apiRequest } from "./client";
import { decodeCells, openChannel, type LinkState } from "./orderflowSocket";

/** The Indian order-flow feed (docs/indian-orderflow). Owners only. Times are UTC milliseconds, prices are text. */
export type IndiaSourceId = "upstox" | "simulated" | "simulated_deep";
export type IndiaFeedState = "STOPPED" | "CONNECTING" | "LIVE" | "RECONNECTING" | "TOKEN_ENDED" | "PLAN_ENDED";
export type IndiaQuality = "VERIFIED" | "PROVIDER_AGGREGATED" | "ESTIMATED" | "PARTIAL" | "STALE" | "GAP_DETECTED" | "UNKNOWN";
export type FlowState = "VERIFIED_SUPPORTED" | "PARTIALLY_SUPPORTED" | "ESTIMATED_ONLY" | "NOT_SUPPORTED" | "NOT_YET_TESTED";

export interface FeedCapabilities {
  provider: string;
  label: string;
  simulated: boolean;
  depth_levels: number;
  sequence: boolean;
  trades: "NONE" | "PRINTS" | "WITH_SIDE";
  open_interest: boolean;
  flow_state: FlowState;
  cost_note: string;
}

export interface IndiaProvider {
  id: IndiaSourceId;
  label: string;
  simulated: boolean;
  /** What the owner still has to do before it can start. Empty when nothing. */
  missing: string;
  capabilities: FeedCapabilities;
}

export interface IndiaContract {
  id: string;
  underlying: string;
  kind: "INDEX" | "EQ" | "FUT" | "CE" | "PE";
  expiry: string | null;
  strike: string | null;
  lot_size: number;
  tick_size: string;
  depth_levels: number;
  /** How much of the heatmap the server keeps. */
  heatmap_minutes: number;
  quality: IndiaQuality;
  reason: string;
  last_message_ms: number | null;
  delay_ms: number | null;
  updates_last_minute: number;
  invalid: number;
  last_price: string | null;
  day_volume: number | null;
  open_interest: number | null;
  bid_levels: number;
  ask_levels: number;
  check: { volume_steps: number; every_trade: FlowState };
}

export interface IndiaFault { kind: string; detail: string; started_ms: number; ended_ms: number | null; state: "open" | "repaired" | "lost"; repeats: number }

export interface IndiaHealth {
  state: IndiaFeedState;
  reason: string;
  provider: FeedCapabilities;
  messages: number;
  invalid: number;
  reconnects: number;
  last_message_ms: number | null;
  max_delay_ms: number | null;
  left_out: string[];
  instruments: IndiaContract[];
  faults: IndiaFault[];
}

export interface IndiaFeed {
  enabled: boolean;
  running: boolean;
  source: IndiaSourceId | null;
  /** False when another owner's feed runs: its data is never shown here. */
  mine: boolean;
  problem: string;
  /** Names on the watch list that today's contract file does not have. */
  not_listed: string[];
  health: IndiaHealth | null;
}

/** Row number; resting bids and asks; their totals from the best price outward; marks (1: the bids, 2: the asks are "at least"). In units, not lots.
 * A null quantity is unknown, not empty. */
export type IndiaLadderRow = [row: number, bid: number | null, ask: number | null, bid_total: number | null, ask_total: number | null, marks: number];

export interface IndiaBookFigures { spread: string; bid_qty: number; ask_qty: number; mid: string; microprice: string; weighted_mid: string; ratio: string | null; imbalance: string }

/** Every field is missing when the feed is stopped or the contract is not on it. */
export interface IndiaDomData {
  /** Highest price first; null without a book that can be shown. */
  rows: IndiaLadderRow[] | null;
  /** Levels counted and (bids - asks) / (bids + asks); null where a side shows fewer levels. */
  imbalance: [number, string | null][];
  figures: IndiaBookFigures | null;
  book_ms: number | null;
  last: number | null;
  last_qty: number | null;
  last_ms: number | null;
  day_volume: number | null;
  open_interest: number | null;
  total_buy_qty: number | null;
  total_sell_qty: number | null;
  /** How many prices a side the feed sends. */
  levels: number;
}

export interface IndiaDomMessage {
  status: IndiaQuality | "STOPPED";
  reason: string;
  /** Best bid and ask in ticks; null for a side without orders. */
  best: [number | null, number | null] | null;
  data: Partial<IndiaDomData>;
}

/** One name to follow, besides the index or share itself. */
export interface IndiaWatch {
  underlying: string;
  exchange: "NSE" | "BSE";
  future: boolean;
  next_future: boolean;
  /** null: no options; 0: at the money; 1: one more strike each way. */
  strikes_around: number | null;
  option_expiries: number;
}

export interface IndiaWatchList {
  items: IndiaWatch[];
  /** False until the owner has saved a list: everybody starts with the same one. */
  chosen: boolean;
  /** The most contracts the feed streams. */
  limit: number;
}

const BASE = "/api/v1/india-orderflow";

export const getIndiaProviders = (signal?: AbortSignal) => apiRequest<{ providers: IndiaProvider[] }>(`${BASE}/providers`, { signal }).then((r) => r.providers);
export const getIndiaFeed = (signal?: AbortSignal) => apiRequest<IndiaFeed>(`${BASE}/feed-health`, { signal });
export const startIndiaFeed = (source: IndiaSourceId) => apiRequest<IndiaFeed>(`${BASE}/feed/start`, { method: "POST", body: JSON.stringify({ source }) });
export const stopIndiaFeed = () => apiRequest<IndiaFeed>(`${BASE}/feed/stop`, { method: "POST" });
export const getIndiaWatchList = (signal?: AbortSignal) => apiRequest<IndiaWatchList>(`${BASE}/watch-list`, { signal });
/** The exchange is the server's to know, so it is not sent. */
export const saveIndiaWatchList = (items: IndiaWatch[]) => apiRequest<IndiaWatchList>(`${BASE}/watch-list`, {
  method: "PUT",
  body: JSON.stringify({ items: items.map((w) => ({ underlying: w.underlying, future: w.future, next_future: w.next_future, strikes_around: w.strikes_around, option_expiries: w.option_expiries })) }),
});

/** The heatmap of one contract: the past in parts, then each second once. `stale`: no message for so long that the book may be old. */
export interface IndiaHeatMessage extends HeatPart { status: IndiaQuality | "STOPPED"; reason: string }

export function openIndiaHeatmap(instrumentId: string, params: { row: number; minutes: number }, onMessage: (message: IndiaHeatMessage) => void, onLink: (state: LinkState) => void): () => void {
  return openChannel(`${BASE}/ws`, "heatmap", instrumentId, params, undefined, (message) => {
    const { status, reason, best, data } = message as unknown as IndiaDomMessage & { data: { first?: boolean; last?: boolean; columns?: (Omit<HeatColumn, "cells"> & { cells: string })[] } };
    onMessage({
      status, reason, first: data.first === true, last: data.last !== false, trades: [],
      best: best === null || best[0] === null || best[1] === null ? null : [best[0], best[1]],
      columns: (data.columns ?? []).map((column) => ({ ...column, cells: decodeCells(column.cells) })),
    });
  }, onLink);
}

/** The live ladder of one contract, until the returned function is called. */
export function openIndiaDom(instrumentId: string, params: { row: number; half: number }, onMessage: (message: IndiaDomMessage) => void, onLink: (state: LinkState) => void): () => void {
  return openChannel(`${BASE}/ws`, "dom", instrumentId, params, undefined, (message) => onMessage(message as unknown as IndiaDomMessage), onLink);
}
