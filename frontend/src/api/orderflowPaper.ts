import type { AiCallUsage } from "./ai";
import { apiRequest } from "./client";
import type { FlowAnalysis, FlowFact } from "./orderflowAnalysis";
import type { FeedInstrument } from "./orderflowFeed";

/** Paper trades and backtests on order flow (docs/orderflow/API_DESIGN.md §6). Simulated only: no route here places an order. */
export interface RunSettings {
  capital: string;
  fee_percent: string;
  slippage_ticks: number;
  latency_ms: number;
  funding_percent: string;
  leverage: number;
  max_qty: string;
  max_trade_loss: string | null;
  max_daily_loss: string | null;
}

export type RunStatus = "running" | "closing" | "ended" | "cancelled" | "failed";

export interface PaperRun {
  id: string;
  kind: "paper" | "backtest";
  status: RunStatus;
  message: string;
  strategy: { version_id: string; version: number; name: string };
  instrument: FeedInstrument;
  settings: RunSettings;
  from: string;
  to: string | null;
  /** How far a backtest has come. */
  done: string | null;
  created_at: string;
  ended_at: string | null;
  trades: number;
  net: string;
}

/** Money is in the contract's quote currency, as text. */
export interface PaperTrade {
  seq: number;
  side: "LONG" | "SHORT";
  qty: string;
  signal_at: string;
  entry_at: string;
  entry_price: string;
  exit_at: string;
  exit_price: string;
  exit_reason: string;
  stop: string;
  target: string | null;
  unseen_seconds: number;
  gross: string;
  fees: string;
  funding: string;
  net: string;
  spread_cost: string;
  slippage_cost: string;
  worst: string;
  best: string;
}

export interface TradeDetail extends PaperTrade { entry_features: FlowFact[]; exit_features: FlowFact[] }

interface Part { trades: number; won: number; net: string }

export interface RunReport {
  final_equity: string;
  net_pnl: string;
  gross_pnl: string;
  net_return: string;
  max_drawdown: string;
  win_rate: string | null;
  profit_factor: string | null;
  expectancy: string | null;
  avg_win: string | null;
  avg_loss: string | null;
  won: number;
  fees: string;
  funding: string;
  spread_cost: string;
  slippage_cost: string;
  held_seconds: number;
  by_side: (Part & { side: "LONG" | "SHORT" })[];
  by_exit: (Part & { reason: string })[];
}

export interface OpenPosition {
  side: "LONG" | "SHORT"; qty: string; entry_at: string; entry_price: string; stop: string; trailed: boolean; target: string | null;
  price: string | null; priced_at: string | null; result: string | null; fee: string; funding: string;
}

export interface RunDetail extends PaperRun {
  report: RunReport;
  /** The newest first. */
  trade_list: PaperTrade[];
  notes: { at: string; rule: string; detail: string }[];
  result: { fingerprint: string; unrecorded_seconds: number; gaps: [string, string][]; gaps_more: number } | null;
  /** Only for a paper run that is still open. */
  live: { feed: boolean; checked: string | null; cash: string; position: OpenPosition | null; problem: string } | null;
}

export interface RunList { runs: PaperRun[]; defaults: RunSettings; funding_hours: number; max_days: number }

export type NewRun = { instrument_id: string; version_id: string; settings: RunSettings } & ({ kind: "paper" } | { kind: "backtest"; from: string; to: string });

export type RunReview = Pick<FlowAnalysis, "outcome" | "answer" | "problems" | "attempts" | "facts" | "data_source"> & { usage: AiCallUsage };

const BASE = "/api/v1/orderflow/runs";
const one = (id: string) => `${BASE}/${encodeURIComponent(id)}`;

export const getRuns = (signal?: AbortSignal) => apiRequest<RunList>(BASE, { signal });
export const getRun = (id: string, signal?: AbortSignal) => apiRequest<RunDetail>(one(id), { signal });
export const getRunTrade = (id: string, seq: number, signal?: AbortSignal) => apiRequest<TradeDetail>(`${one(id)}/trades/${seq}`, { signal });
export const startRun = (body: NewRun) => apiRequest<RunDetail>(BASE, { method: "POST", body: JSON.stringify(body) });
export const stopRun = (id: string) => apiRequest<RunDetail>(`${one(id)}/stop`, { method: "POST" });
export const deleteRun = (id: string) => apiRequest<{ deleted: boolean }>(one(id), { method: "DELETE" });
/** Calls the user's own AI provider and spends tokens. Nothing is stored. */
export const reviewRun = (id: string, question: string) => apiRequest<RunReview>(`${one(id)}/review`, { method: "POST", body: JSON.stringify({ question }) });
