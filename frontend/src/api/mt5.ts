import { apiRequest } from "./client";

const BASE = "/api/v1/mt5";

export type Mt5State = "never_seen" | "online" | "offline";

/** Reported by the bridge. Money is text; the bridge never sends a float. */
export interface Mt5Account {
  login: string;
  server: string;
  name?: string;
  currency: string;
  trade_mode: "demo" | "contest" | "real";
  leverage: number;
  balance: string;
  equity: string;
  /** Optional: an older bridge does not report them. */
  margin?: string;
  margin_free?: string;
  margin_level?: string;
}

export interface Mt5Quote {
  symbol: string;
  bid: string;
  ask: string;
  time_msc: number;
  digits: number;
}

export interface Mt5Terminal {
  build: number;
  connected: boolean;
  trade_allowed: boolean;
  company: string;
}

export interface Mt5Connection {
  id: string;
  label: string;
  state: Mt5State;
  last_seen_at: string | null;
  bridge_version: string;
  /** null until the bridge has checked in once. */
  is_demo: boolean | null;
  account: Mt5Account | null;
  terminal: Mt5Terminal | null;
  quote: Mt5Quote | null;
  orders_allowed: boolean;
  orders_note: string;
  /** Step 2: the server switch, the kill switch and what the bridge says about its own trading input. */
  orders_enabled?: boolean;
  kill_switch?: boolean;
  bridge_trading?: { allowed: boolean; max_lots_per_order: string; max_open_positions: number; done: number; refused: number; last: string } | null;
  created_at: string;
  /** Docs/29 section 10: step 1 facts. */
  server_utc_offset_seconds?: number | null;
  symbols_count?: number;
  symbols_synced_at?: string | null;
  watch_count?: number;
  deals_total?: number | null;
}

export interface Mt5Created {
  connection: Mt5Connection;
  /** Shown once. Never stored by the app. */
  token: string;
}

export const listMt5Connections = (): Promise<{ items: Mt5Connection[] }> => apiRequest(`${BASE}/connections`);

export const createMt5Connection = (label: string): Promise<Mt5Created> =>
  apiRequest(`${BASE}/connections`, { method: "POST", body: JSON.stringify({ label }) });

export const rotateMt5Token = (id: string): Promise<{ token: string }> =>
  apiRequest(`${BASE}/connections/${encodeURIComponent(id)}/token`, { method: "POST" });

export const deleteMt5Connection = (id: string): Promise<null> =>
  apiRequest(`${BASE}/connections/${encodeURIComponent(id)}`, { method: "DELETE" });

// ---------------------------------------------------------------- step 1: read-only broker data (docs/29 section 10)

/** A symbol's trading hours: HH:MM ranges in UTC per weekday. */
export type Mt5Sessions = Record<"mon" | "tue" | "wed" | "thu" | "fri" | "sat" | "sun", [string, string][]>;

/** Everything the broker reported for one symbol. Prices, sizes and swaps are decimal strings. */
export interface Mt5Symbol {
  name: string;
  base_name: string;
  group: string;
  path: string;
  description: string;
  digits: number;
  point: string;
  contract_size: string;
  tick_size: string;
  tick_value: string;
  volume_min: string;
  volume_max: string;
  volume_step: string;
  currency_base: string;
  currency_profit: string;
  currency_margin: string;
  trade_mode: number;
  calc_mode: number;
  swap_mode: number;
  swap_long: string;
  swap_short: string;
  stops_level: number;
  sessions: Mt5Sessions;
  active: boolean;
  updated_at: string;
}

export interface Mt5SymbolPage {
  items: Mt5Symbol[];
  total: number;
}

export interface Mt5SymbolQuery {
  search?: string;
  group?: string;
  active?: boolean;
  limit?: number;
  offset?: number;
}

export interface Mt5Watch {
  symbols: string[];
  max: number;
}

/** A watched symbol's latest price. Every price field is null before the first quote arrives. */
export interface Mt5QuoteRow {
  symbol: string;
  bid: string | null;
  ask: string | null;
  time_msc: number | null;
  digits: number | null;
  age_ms: number | null;
}

export interface Mt5Position {
  ticket: number;
  symbol: string;
  side: "buy" | "sell";
  volume: string;
  price_open: string;
  sl: string;
  tp: string;
  price_current: string;
  swap: string;
  profit: string;
  time_msc: number;
  magic: number;
  comment: string;
}

export interface Mt5Order {
  ticket: number;
  symbol: string;
  type: string;
  volume: string;
  price: string;
  sl: string;
  tp: string;
  time_setup_msc: number;
  expiration: number;
  magic: number;
  comment: string;
}

export interface Mt5Snapshot<T> {
  items: T[];
  updated_at: string | null;
}

export interface Mt5Deal {
  ticket: number;
  order: number;
  position_id: number;
  symbol: string;
  type: string;
  entry: string;
  volume: string;
  price: string;
  commission: string;
  swap: string;
  profit: string;
  time_msc: number;
  magic: number;
  comment: string;
}

export interface Mt5DealPage {
  items: Mt5Deal[];
  total: number;
}

export type Mt5Timeframe = "M1" | "M5" | "M15" | "M30" | "H1" | "H4" | "D1";
export const MT5_TIMEFRAMES: readonly Mt5Timeframe[] = ["M1", "M5", "M15", "M30", "H1", "H4", "D1"];

export type Mt5RequestStatus = "queued" | "running" | "done" | "failed" | "expired";

export interface Mt5HistoryRequest {
  id: string;
  symbol: string;
  timeframe: Mt5Timeframe;
  from: string;
  to: string;
  status: Mt5RequestStatus;
  chunks_received: number;
  bars_received: number;
  bars_stored: number;
  error: string;
  created_at: string;
  updated_at: string;
}

/** Closed bars only; OHLC is the mid price (bid plus half the spread). Volume is the tick count. */
export interface Mt5CandleRow {
  time: string;
  open: string;
  high: string;
  low: string;
  close: string;
  volume: string;
  spread: string | null;
}

export interface Mt5Candles {
  symbol: string;
  timeframe: Mt5Timeframe;
  source: "fx_mt5";
  price: "mid";
  items: Mt5CandleRow[];
}

export type Mt5IndicatorName = "EMA" | "SMA" | "RSI" | "ATR" | "MACD" | "VWAP" | "BBANDS" | "STOCH" | "SUPERTREND";

export interface Mt5IndicatorResponse {
  name: Mt5IndicatorName;
  timeframe: Mt5Timeframe;
  params: Record<string, number>;
  series: Record<string, [string, string | null][]>;
}

const conn = (id: string) => `${BASE}/connections/${encodeURIComponent(id)}`;

function query(values: Record<string, string | number | boolean | undefined>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value !== undefined && value !== "") params.set(key, String(value));
  }
  const text = params.toString();
  return text === "" ? "" : `?${text}`;
}

export const listMt5Symbols = (id: string, q: Mt5SymbolQuery = {}): Promise<Mt5SymbolPage> =>
  apiRequest(`${conn(id)}/symbols${query({ ...q })}`);

export const getMt5Symbol = (id: string, name: string): Promise<Mt5Symbol> =>
  apiRequest(`${conn(id)}/symbols/${encodeURIComponent(name)}`);

export const getMt5Watch = (id: string): Promise<Mt5Watch> => apiRequest(`${conn(id)}/watch`);

export const putMt5Watch = (id: string, symbols: string[]): Promise<Mt5Watch> =>
  apiRequest(`${conn(id)}/watch`, { method: "PUT", body: JSON.stringify({ symbols }) });

export const getMt5Quotes = (id: string): Promise<{ items: Mt5QuoteRow[] }> => apiRequest(`${conn(id)}/quotes`);

export const getMt5Positions = (id: string): Promise<Mt5Snapshot<Mt5Position>> => apiRequest(`${conn(id)}/positions`);

export const getMt5Orders = (id: string): Promise<Mt5Snapshot<Mt5Order>> => apiRequest(`${conn(id)}/orders`);

export const getMt5Deals = (id: string, q: { from?: string; to?: string; limit?: number; offset?: number } = {}): Promise<Mt5DealPage> =>
  apiRequest(`${conn(id)}/deals${query({ ...q })}`);

export const createMt5HistoryRequest = (
  id: string,
  body: { symbol: string; timeframe: Mt5Timeframe; from: string; to: string },
): Promise<Mt5HistoryRequest> => apiRequest(`${conn(id)}/history-requests`, { method: "POST", body: JSON.stringify(body) });

export const listMt5HistoryRequests = (id: string): Promise<{ items: Mt5HistoryRequest[] }> =>
  apiRequest(`${conn(id)}/history-requests`);

export const getMt5Candles = (
  id: string,
  q: { symbol: string; timeframe: Mt5Timeframe; from?: string; to?: string; limit?: number },
): Promise<Mt5Candles> => apiRequest(`${conn(id)}/candles${query({ ...q })}`);

export const getMt5Indicator = (
  id: string,
  q: { symbol: string; timeframe: Mt5Timeframe; name: Mt5IndicatorName; to?: string; limit?: number } & Record<string, string | number | undefined>,
): Promise<Mt5IndicatorResponse> => apiRequest(`${conn(id)}/indicators${query({ ...q })}`);

// ---------------------------------------------------------------- step 2: orders on a demo account (docs/29 section 12)

export type Mt5OrderAction = "market" | "limit" | "stop" | "modify_position" | "modify_order" | "cancel_order" | "close_position";
export type Mt5OrderStatus = "queued" | "sent" | "done" | "rejected" | "expired" | "cancelled" | "unknown";

/** One check the app ran before queuing an order, with its outcome. */
export interface Mt5OrderCheck {
  name: string;
  ok: boolean;
  detail: string;
}

/** An order the app asked the bridge to carry out. Prices, sizes and money are strings. */
export interface Mt5OrderRecord {
  id: string;
  connection_id: string;
  source: string;
  action: Mt5OrderAction;
  symbol: string;
  side: "buy" | "sell" | null;
  volume: string | null;
  price: string | null;
  sl: string | null;
  tp: string | null;
  deviation_points: number;
  position_ticket: number | null;
  order_ticket: number | null;
  comment: string;
  status: Mt5OrderStatus;
  reason: string;
  checks: Mt5OrderCheck[];
  result: {
    retcode: number | null;
    message: string;
    order_ticket: number | null;
    deal_ticket: number | null;
    price: string | null;
    volume: string | null;
    bridge_time_msc: number | null;
  };
  created_at: string;
  sent_at: string | null;
  finished_at: string | null;
  expires_at: string;
  took_ms: number | null;
}

/** What the app sends: strings for money, prices and volumes. A stop left out of a modify stays as it is. */
export interface Mt5OrderRequest {
  action: Mt5OrderAction;
  symbol?: string;
  side?: "buy" | "sell";
  volume?: string;
  price?: string;
  sl?: string;
  tp?: string;
  deviation_points?: number;
  position_ticket?: number;
  order_ticket?: number;
}

export interface Mt5Risk {
  max_lots_per_order: string;
  max_open_positions: number;
  max_total_lots: string;
  daily_loss_limit: string | null;
  effective_daily_loss_limit: string | null;
  daily_loss_is_default: boolean;
  day_start_balance: string | null;
  loss_today: string | null;
  require_stop: boolean;
  kill_switch: boolean;
  allowed_symbols: string[] | null;
  effective_allowed_symbols: string[];
  updated_at: string | null;
  defaults: { max_lots_per_order: string; max_open_positions: number; max_total_lots: string; daily_loss_percent: string };
}

/** A field left out stays as it is; null resets the daily loss limit or the allowed symbols to their default. */
export type Mt5RiskChange = Partial<{
  max_lots_per_order: string;
  max_total_lots: string;
  max_open_positions: number;
  daily_loss_limit: string | null;
  require_stop: boolean;
  kill_switch: boolean;
  allowed_symbols: string[] | null;
}>;

export interface Mt5OrdersLogQuery {
  status?: Mt5OrderStatus;
  symbol?: string;
  action?: Mt5OrderAction;
  from?: string;
  to?: string;
  limit?: number;
  offset?: number;
}

export const createMt5Order = (id: string, body: Mt5OrderRequest): Promise<Mt5OrderRecord> =>
  apiRequest(`${conn(id)}/orders`, { method: "POST", body: JSON.stringify(body) });

export const closeAllMt5 = (id: string): Promise<{ items: Mt5OrderRecord[] }> =>
  apiRequest(`${conn(id)}/close-all`, { method: "POST" });

export const listMt5OrdersLog = (id: string, q: Mt5OrdersLogQuery = {}): Promise<{ items: Mt5OrderRecord[]; total: number }> =>
  apiRequest(`${conn(id)}/orders-log${query({ ...q })}`);

export const getMt5OrderRecord = (id: string, orderId: string): Promise<Mt5OrderRecord> =>
  apiRequest(`${conn(id)}/orders/${encodeURIComponent(orderId)}`);

export const getMt5Risk = (id: string): Promise<Mt5Risk> => apiRequest(`${conn(id)}/risk`);

export const putMt5Risk = (id: string, change: Mt5RiskChange): Promise<Mt5Risk> =>
  apiRequest(`${conn(id)}/risk`, { method: "PUT", body: JSON.stringify(change) });
