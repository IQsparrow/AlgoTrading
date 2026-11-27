import { apiRequest } from "./client";
import type { BacktestMetrics, Timeframe } from "./types";

/** Forex is simulation only (GLOBAL-SIM): no broker and no orders. Numbers travel as strings. */

export interface FxPair {
  instrument_id: string;
  symbol: string;
  name: string;
  base_currency: string;
  quote_currency: string;
  pip_size: string;
  point_size: string;
  quote_precision: number;
  contract_size: number;
  lot_step: string;
  lot_sizes: Record<string, string>;
  typical_spread_pips: string;
  /** "" (no bars yet), "fx_synthetic" or "fx_csv". */
  data_source: string;
}

export interface FxPairs {
  badge: string;
  data_sources: string[];
  items: FxPair[];
}

export interface FxMarket {
  badge: string;
  as_of: string;
  is_open: boolean;
  trading_day: string;
  sessions: string[];
  closes_at: string | null;
  opens_at: string | null;
  hours: string;
}

/** [ts, open, high, low, close, volume, open_interest|null, flags, spread|null]; OHLC is the mid price. */
export type FxCandleRow = [string, string, string, string, string, string, string | null, string[], string | null];

export interface FxCostModel {
  model: Record<string, string | null>;
  model_hash: string;
  fields: Record<string, string>;
  notes: string;
}

export interface FxSizeRequest {
  instrument_id: string;
  equity: string;
  risk_percent: string;
  stop_pips: string;
  account_currency: string;
  max_lots?: string;
  leverage?: string;
}

export interface FxSizeResult {
  symbol: string;
  account_currency: string;
  lots: string;
  units: string;
  stop_pips: string;
  pip_value_per_lot: string;
  risk_asked: string;
  risk_amount: string;
  too_small: boolean;
  notional: string;
  margin: string | null;
  rates_used: Record<string, string>;
  data_source: string;
}

/** Cost model overrides; a field left out keeps the simulation default. */
export type FxCostFields = Partial<
  Record<
    | "spread_pips"
    | "slippage_pips"
    | "commission_per_lot"
    | "commission_currency"
    | "swap_long_pips"
    | "swap_short_pips"
    | "max_spread_pips",
    string
  >
>;

export interface FxCostRequest {
  instrument_id: string;
  side: "BUY" | "SELL";
  lots: string;
  entry_ts: string;
  exit_ts: string;
  account_currency: string;
  model: FxCostFields;
}

export interface FxCosts {
  spread: string;
  slippage: string;
  commission: string;
  swap: string;
  nights: number;
  charged: string;
  total: string;
}

export interface FxCostResult {
  symbol: string;
  account_currency: string;
  spread_pips_used: string;
  costs: FxCosts;
  model: Record<string, string | null>;
  model_hash: string;
}

export interface FxBacktestOptions {
  account_currency: string;
  leverage: string;
  max_lots?: string;
  flatten_before_weekend: boolean;
  cost_model: FxCostFields;
}

export interface FxBacktestRequest {
  strategy_version_id: string;
  instrument_id: string;
  from_ts: string;
  to_ts: string;
  initial_capital: string;
  fx: FxBacktestOptions;
}

export interface FxRun {
  id: string;
  instrument_id: string;
  timeframe: Timeframe;
  from_ts: string;
  to_ts: string;
  cost_model: Record<string, string | null>;
  config: Record<string, unknown>;
  data_snapshot: Record<string, unknown>;
  result_sha256: string;
  metrics: BacktestMetrics;
  costs_itemized: Record<string, string>;
  created_at: string;
}

export interface FxReportTrade {
  seq: number;
  qty: number;
  lots: string;
  side: "BUY" | "SELL";
  entry_ts: string;
  entry_price: string;
  exit_ts: string;
  exit_price: string;
  exit_reason: string;
  pips: string;
  gross_pnl: string;
  costs: string;
  net_pnl: string;
  margin: string;
  fx_costs: { commission: string; swap: string; nights: number; spread: string; slippage: string };
}

export interface FxReport {
  run_id: string;
  trades: FxReportTrade[];
  skipped: { ts: string; reason: string }[];
  equity_curve: { ts: string; equity: string }[];
  stopped_out: boolean;
}

const BASE = "/api/v1/fx";

export const listFxPairs = (): Promise<FxPairs> => apiRequest(`${BASE}/pairs`);
export const seedFxPairs = (): Promise<{ created: number; items: FxPair[] }> =>
  apiRequest(`${BASE}/pairs/seed`, { method: "POST" });
export const getFxMarket = (): Promise<FxMarket> => apiRequest(`${BASE}/market`);
export const getFxCostModel = (): Promise<FxCostModel> => apiRequest(`${BASE}/cost-model`);

export const sizeFxPosition = (body: FxSizeRequest): Promise<FxSizeResult> =>
  apiRequest(`${BASE}/position-size`, { method: "POST", body: JSON.stringify(body) });

export const estimateFxCosts = (body: FxCostRequest): Promise<FxCostResult> =>
  apiRequest(`${BASE}/estimate-costs`, { method: "POST", body: JSON.stringify(body) });

/** The first request for a pair builds its synthetic history and can take a few seconds. */
export function listFxCandles(
  instrumentId: string,
  timeframe: Timeframe,
  range: { from?: string; to?: string; limit?: number } = {},
): Promise<FxCandleRow[]> {
  const query = new URLSearchParams({ instrument_id: instrumentId, timeframe, limit: String(range.limit ?? 500) });
  if (range.from !== undefined) query.set("from", range.from);
  if (range.to !== undefined) query.set("to", range.to);
  return apiRequest(`/api/v1/candles?${query.toString()}`);
}

/** Runs synchronously. A refusal arrives as ApiError with code BACKTEST_REFUSED. */
export const createFxBacktest = (body: FxBacktestRequest): Promise<FxRun> =>
  apiRequest("/api/v1/backtests", { method: "POST", body: JSON.stringify(body) });

export const getFxReport = (runId: string): Promise<FxReport> => apiRequest(`/api/v1/backtests/${runId}/report`);
