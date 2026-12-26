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
  /** Bridge 0.4.0: netting and exchange hold one position per symbol; hedging holds several. */
  margin_mode?: "netting" | "exchange" | "hedging";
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
  /** Step 3: the server switch for strategy bots. */
  bots_enabled?: boolean;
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

/** A symbol that has stored bars, with what a backtest of it needs to know (docs/29 section 11.4). */
export interface Mt5SeriesItem {
  /** The id a backtest names as `instrument_id`. */
  instrument_id: string;
  symbol: string;
  description: string;
  /** Why a backtest of this symbol would be refused for its modes, or null. */
  refusal: string | null;
  timeframes: { timeframe: Mt5Timeframe; bars: number; from: string; to: string }[];
}

export const listMt5Series = (id: string): Promise<{ items: Mt5SeriesItem[] }> => apiRequest(`${conn(id)}/series`);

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

export const getMt5Risk = (id: string): Promise<Mt5Risk> => apiRequest(`${conn(id)}/risk`);

export const putMt5Risk = (id: string, change: Mt5RiskChange): Promise<Mt5Risk> =>
  apiRequest(`${conn(id)}/risk`, { method: "PUT", body: JSON.stringify(change) });

// ---------------------------------------------------------------- step 3: strategy bots on a demo account (docs/29 section 13)

export type Mt5BotStatus = "stopped" | "starting" | "running" | "paused" | "error";
export type Mt5BotMode = "approval" | "auto";
export type Mt5SizingMethod = "fixed_lots" | "risk_percent";
export type Mt5OnStop = "keep" | "close";
/** rules: the strategy's entry rules decide. external: outside signals (Telegram) ask; the bot's own stop, size and limits apply. */
export type Mt5SignalSource = "rules" | "external";

/** A pinned strategy version running on one symbol and timeframe. Sizes and money are strings. */
export interface Mt5Deployment {
  id: string;
  connection_id: string;
  label: string;
  strategy_id: string | null;
  strategy_name: string | null;
  strategy_version_id: string;
  strategy_version: number | null;
  /** The built-in model this version runs (Trendline Breaker), or null for plain rules. */
  signal_model: (Mt5TlbParams & { name: "trendline_breaker"; entry_mode: "close" | "limit_at_line"; target_basis: "fill" | "line" }) | null;
  symbol: string;
  timeframe: Mt5Timeframe;
  sizing: { method: Mt5SizingMethod; value: string };
  mode: Mt5BotMode;
  signal_source: Mt5SignalSource;
  limits: { max_open_positions: number; max_trades_per_day: number | null; daily_loss_limit: string | null };
  on_stop: Mt5OnStop;
  status: Mt5BotStatus;
  status_note: string;
  bars_needed: number;
  last_bar_at: string | null;
  gap: { from: string; to: string | null } | null;
  open_positions: { ticket: number; side: "buy" | "sell"; volume: string; price_open: string; sl: string; tp: string; profit: string }[];
  pending_entries: number;
  /** Account currency, closed today (UTC) plus what is open. */
  today: string;
  started_at: string | null;
  stopped_at: string | null;
  created_at: string;
}

export interface Mt5BotEvent {
  at: string;
  kind: string;
  text: string;
  order_id: string | null;
}

export interface Mt5DeploymentDetail extends Mt5Deployment {
  events: Mt5BotEvent[];
}

export interface Mt5DeploymentBody {
  strategy_version_id: string;
  symbol: string;
  timeframe: Mt5Timeframe;
  sizing: { method: Mt5SizingMethod; value: string };
  mode: Mt5BotMode;
  max_open_positions: number;
  max_trades_per_day: number | null;
  daily_loss_limit: string | null;
  on_stop: Mt5OnStop;
  label: string;
  signal_source: Mt5SignalSource;
}

/** One outside signal a bot received and what became of it. */
export interface Mt5BotSignal {
  id: string;
  action: "ENTER_LONG" | "ENTER_SHORT" | "EXIT";
  source: string;
  note: string;
  status: "queued" | "taken" | "not_taken" | "expired" | "replaced";
  detail: string;
  received_at: string;
  settled_at: string | null;
}

/** What the create form shows before a bot is made: the history it will load and the checks every order meets. */
export interface Mt5DeploymentPreview {
  ok: boolean;
  problem: string | null;
  bars_needed?: number;
  history_days?: number;
  late_window_seconds?: number;
  checks?: { name: string; text: string }[];
  bot_checks?: string[];
  margin_mode?: string | null;
}

export type Mt5DecisionOutcome = "none" | "enter_long" | "enter_short" | "exit" | "blocked" | "late" | "gap" | "no_data" | "error" | "evaluating" | "interrupted";

export interface Mt5Decision {
  id: string;
  bar_time: string;
  received_at: string;
  outcome: Mt5DecisionOutcome;
  reason: string;
  /** Close and every indicator value at the bar, as text, and which rules held. */
  values: Record<string, string | null | { long_entry: boolean; short_entry: boolean; long_exit: boolean; short_exit: boolean }>;
  order_id: string | null;
  approval_id: string | null;
}

export interface Mt5BotTrade {
  position_id: number;
  side: "buy" | "sell";
  volume: string;
  opened_at: string;
  closed_at: string | null;
  open_price: string;
  close_price: string | null;
  profit: string;
  swap: string;
  commission: string;
  net: string;
  order_id: string;
}

export interface Mt5BotResults {
  currency: string;
  trades: number;
  open_trades: number;
  wins: number;
  losses: number;
  win_rate: string | null;
  profit: string;
  gross_profit: string;
  gross_loss: string;
  largest_loss: string;
  swap: string;
  commission: string;
  today_closed: string;
  today_floating: string;
  today: string;
  items: Mt5BotTrade[];
}

export interface Mt5Approval {
  id: string;
  connection_id: string;
  deployment_id: string;
  label: string;
  symbol: string;
  timeframe: Mt5Timeframe;
  action: "enter" | "exit";
  plan: { side?: "buy" | "sell"; position_ticket?: number; why?: string };
  status: "waiting" | "approved" | "rejected" | "expired" | "refused";
  created_at: string;
  expires_at: string;
  expires_in_ms: number;
  order_id: string | null;
}

export const listMt5Deployments = (id: string): Promise<{ items: Mt5Deployment[]; bots_enabled: boolean }> =>
  apiRequest(`${conn(id)}/deployments`);

export const previewMt5Deployment = (id: string, body: Mt5DeploymentBody): Promise<Mt5DeploymentPreview> =>
  apiRequest(`${conn(id)}/deployments/preview`, { method: "POST", body: JSON.stringify(body) });

export const createMt5Deployment = (id: string, body: Mt5DeploymentBody): Promise<Mt5Deployment> =>
  apiRequest(`${conn(id)}/deployments`, { method: "POST", body: JSON.stringify(body) });

const dep = (id: string, depId: string) => `${conn(id)}/deployments/${encodeURIComponent(depId)}`;

export const getMt5Deployment = (id: string, depId: string): Promise<Mt5DeploymentDetail> => apiRequest(dep(id, depId));

export const startMt5Deployment = (id: string, depId: string): Promise<Mt5Deployment> =>
  apiRequest(`${dep(id, depId)}/start`, { method: "POST" });

export const pauseMt5Deployment = (id: string, depId: string): Promise<Mt5Deployment> =>
  apiRequest(`${dep(id, depId)}/pause`, { method: "POST" });

export const stopMt5Deployment = (id: string, depId: string): Promise<{ deployment: Mt5Deployment; close_orders: Mt5OrderRecord[] }> =>
  apiRequest(`${dep(id, depId)}/stop`, { method: "POST" });

export const deleteMt5Deployment = (id: string, depId: string): Promise<void> => apiRequest(dep(id, depId), { method: "DELETE" });

export const listMt5Decisions = (id: string, depId: string, q: { limit?: number; offset?: number } = {}): Promise<{ items: Mt5Decision[]; total: number }> =>
  apiRequest(`${dep(id, depId)}/decisions${query({ ...q })}`);

export const listMt5DeploymentOrders = (id: string, depId: string, q: { limit?: number; offset?: number } = {}): Promise<{ items: Mt5OrderRecord[]; total: number }> =>
  apiRequest(`${dep(id, depId)}/orders${query({ ...q })}`);

export const listMt5Signals = (id: string, depId: string): Promise<{ items: Mt5BotSignal[]; enabled: boolean }> =>
  apiRequest(`${dep(id, depId)}/signals`);

export const getMt5DeploymentResults = (id: string, depId: string): Promise<Mt5BotResults> => apiRequest(`${dep(id, depId)}/results`);

export const listMt5Approvals = (): Promise<{ items: Mt5Approval[] }> => apiRequest(`${BASE}/approvals`);

export const approveMt5Order = (approvalId: string): Promise<{ approval: Mt5Approval; order: Mt5OrderRecord | null; note: string }> =>
  apiRequest(`${BASE}/approvals/${encodeURIComponent(approvalId)}/approve`, { method: "POST" });

export const rejectMt5Order = (approvalId: string): Promise<{ approval: Mt5Approval }> =>
  apiRequest(`${BASE}/approvals/${encodeURIComponent(approvalId)}/reject`, { method: "POST" });


// ---------------------------------------------------------------- Trendline Breaker (docs/29 section 14)

export interface Mt5TlbParams {
  swing_length: number;
  retest_bars: number;
  direction: "both" | "long" | "short";
  stop_buffer_ticks: number;
  risk_reward: string;
  max_bars_in_trade: number;
}

export interface Mt5TlbSegment {
  side: "long" | "short";
  from_epoch: number;
  from_price: string;
  to_epoch: number;
  to_price: string;
  broken: boolean;
  dashed: boolean;
  ended: "open" | "dropped" | "used" | "replaced";
}

export interface Mt5TlbEvent {
  time: string;
  epoch: number;
  kind: "break" | "entry" | "rejected" | "dropped" | "tp" | "sl" | "time_exit";
  side: "long" | "short";
  price: string | null;
  stop: string | null;
  target: string | null;
  reason: string;
  marker: "B" | "S" | "TP" | "SL" | "X" | "CLOSE" | null;
}

/** The model runs on the server over stored closed bars (bid prices); the browser only draws it. */
export interface Mt5TlbOverlay {
  model: "trendline_breaker";
  symbol: string;
  /** An MT5 timeframe on the Forex chart, a chart timeframe on the Indian chart. */
  timeframe: string;
  /** "bid" on the MT5 chart; "last" (the stored bar prices) on the Indian chart. */
  price: "bid" | "last";
  /** The From time in use, or null when everything read is shown. */
  from?: string | null;
  params: Mt5TlbParams;
  bars: number;
  first: string | null;
  last: string | null;
  hash: string;
  segments: Mt5TlbSegment[];
  markers: Mt5TlbEvent[];
  events: Mt5TlbEvent[];
  now: { resistance: { state: string; price: string | null; stop: string | null } | null; support: { state: string; price: string | null; stop: string | null } | null };
}

export interface Mt5TlbTradeRow {
  side: "long" | "short";
  entry_time: string;
  entry: string;
  line: string;
  difference: string;
  stop: string;
  target: string;
  exit_time: string | null;
  exit: string | null;
  reason: string;
  points: string;
  money: string;
}

export interface Mt5TlbSet {
  trades: number;
  open_trades: number;
  wins: number;
  win_rate: string | null;
  total_points: string;
  average_points: string | null;
  total_money: string;
  average_money: string | null;
  largest_loss_money: string;
  largest_loss_points: string;
  longest_losing_run: number;
  hash: string;
  rows: Mt5TlbTradeRow[];
  rows_total: number;
}

export interface Mt5TlbReport {
  model: "trendline_breaker";
  symbol: string;
  timeframe: Mt5Timeframe;
  from: string;
  to: string;
  params: Mt5TlbParams;
  entry: { target_basis: "fill" | "line"; max_chase: string | null };
  lots: string;
  commission_per_lot: string;
  bars: number;
  bars_with_warmup: number;
  first_bar: string | null;
  last_bar: string | null;
  spread_missing: boolean;
  point: string;
  tick_value: string;
  currency: string;
  sets: { indicator: Mt5TlbSet; close: Mt5TlbSet; limit: Mt5TlbSet } | null;
  note?: string;
  hash?: string;
  model_hash?: string;
}

export type Mt5TlbQuery = {
  symbol: string;
  timeframe: Mt5Timeframe;
  to?: string;
  /** Leaves out lines, markers and events before this time; the model still runs over every bar read. */
  from?: string;
  bars?: number;
  swing_length: number;
  retest_bars: number;
  direction: string;
  stop_buffer_ticks: number;
  risk_reward: string;
  max_bars_in_trade: number;
};

export const getMt5Tlb = (id: string, q: Mt5TlbQuery): Promise<Mt5TlbOverlay> =>
  apiRequest(`${conn(id)}/models/trendline-breaker${query({ ...q })}`);

export const getMt5TlbReport = (
  id: string,
  q: Omit<Mt5TlbQuery, "to" | "bars"> & { from: string; to: string; lots: string; commission_per_lot: string; target_basis: string; max_chase?: string },
): Promise<Mt5TlbReport> => apiRequest(`${conn(id)}/models/trendline-breaker/report${query({ ...q })}`);
