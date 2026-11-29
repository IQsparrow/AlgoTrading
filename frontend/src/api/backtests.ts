import { apiRequest } from "./client";
import type { BacktestReport, BacktestRun, BacktestTrade } from "./types";

export interface BacktestRequest {
  strategy_version_id: string;
  instrument_id: string;
  from_ts: string;
  to_ts: string;
  initial_capital: string;
  slippage_bps: string;
  cost_model?: string;
  contract_mode?: string;
  lots?: number;
}

/** Runs synchronously. A refusal (1d, data gaps, no bars) arrives as ApiError with code BACKTEST_REFUSED. */
export function createBacktest(body: BacktestRequest): Promise<BacktestRun> {
  return apiRequest<BacktestRun>("/api/v1/backtests", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function getBacktestTrades(runId: string): Promise<BacktestTrade[]> {
  return apiRequest<BacktestTrade[]>(`/api/v1/backtests/${runId}/trades`);
}

export function getBacktestReport(runId: string): Promise<BacktestReport> {
  return apiRequest<BacktestReport>(`/api/v1/backtests/${runId}/report`);
}

/** GET /api/v1/backtests: stored runs, newest first. */
export function listBacktests(): Promise<BacktestRun[]> {
  return apiRequest<BacktestRun[]>("/api/v1/backtests");
}
