import { apiRequest } from "./client";
import type { BacktestRequest } from "./backtests";
import type { FxBacktestOptions } from "./fx";
import type { PremiumSource } from "./types";

const BASE = "/api/v1/backtests/sweeps";

export type RankMetric = "net_return" | "sharpe_like" | "profit_factor" | "expectancy" | "win_rate" | "max_drawdown";

export interface SweepLimits {
  max_parameters: number;
  max_values: number;
  max_combinations: number;
  rank_by: { metric: RankMetric; higher_is_better: boolean }[];
}

/** Whole numbers for indicator settings; decimal strings for everything else. Never a float. */
export type SweepValue = number | string;

export interface SweepParameterInput {
  path: string;
  values: SweepValue[];
}

export interface SweepRequest extends Omit<BacktestRequest, "slippage_bps"> {
  /** Indian runs only; a Forex run takes its costs from `fx.cost_model`. */
  slippage_bps?: string;
  /** Forex pairs only: account currency, leverage, weekend rule and costs, numbers as strings. */
  fx?: FxBacktestOptions;
  parameters: SweepParameterInput[];
  rank_by?: RankMetric;
  split_percent?: number;
  split_ts?: string;
}

/** Ratios are fractions as text ("0.0123" is 1.23%); null when there is no value (no trades, no losses). */
export interface SweepPart {
  net_return: string | null;
  net_pnl: string | null;
  final_equity: string | null;
  max_drawdown: string | null;
  win_rate: string | null;
  profit_factor: string | null;
  expectancy: string | null;
  sharpe_like: string | null;
  total_costs: string | null;
  trades: number;
  result_sha256: string;
}

export interface SweepRow {
  index: number;
  rank: number | null;
  out_of_sample_rank: number | null;
  params: Record<string, SweepValue>;
  in_sample: SweepPart | null;
  out_of_sample: SweepPart | null;
  refused: { stage: "validation" | "in_sample" | "out_of_sample"; reason: string } | null;
}

export interface SweepWindow {
  from_ts: string;
  to_ts: string;
  bars: number;
  candles_sha256: string;
}

export interface SweepSummary {
  id: string;
  strategy_version_id: string;
  instrument_id: string;
  symbol: string;
  timeframe: string;
  from_ts: string;
  to_ts: string;
  split_ts: string;
  rank_by: RankMetric;
  combinations_tried: number;
  combinations_refused: number;
  best_in_sample: { index: number; params: Record<string, SweepValue> } | null;
  warning_codes: string[];
  result_sha256: string;
  created_at: string;
  finished_at: string;
}

export interface Sweep extends SweepSummary {
  instrument_data_source: string;
  premium_source: PremiumSource | null;
  config: Record<string, unknown>;
  split: {
    mode: "percent" | "date";
    percent: number | null;
    split_ts: string;
    in_sample: SweepWindow;
    out_of_sample: SweepWindow;
  };
  parameters: { path: string; values: SweepValue[]; stored_value: SweepValue }[];
  higher_is_better: boolean;
  combinations_ranked: number;
  limits: SweepLimits;
  warnings: { code: string; message: string }[];
  notes: string[];
  rows: SweepRow[];
}

export const getSweepLimits = (): Promise<SweepLimits> => apiRequest(`${BASE}/limits`);

/** Synchronous and can be slow on a large grid. Nothing is saved except the sweep result. */
export const createSweep = (body: SweepRequest): Promise<Sweep> =>
  apiRequest(BASE, { method: "POST", body: JSON.stringify(body) });

export const listSweeps = (): Promise<SweepSummary[]> => apiRequest(BASE);

export const getSweep = (id: string): Promise<Sweep> => apiRequest(`${BASE}/${encodeURIComponent(id)}`);
