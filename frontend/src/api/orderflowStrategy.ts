import { apiRequest } from "./client";
import { figures } from "./orderflowFeed";
import type { StrategyDsl, Timeframe } from "./types";

export interface FlowParam {
  id: string;
  label: string;
  default: string | number;
  /** Empty: a number of 0 or more, written as text. */
  choices: { value: string | number; label: string }[];
}

/** One figure an order-flow condition may use (rule document 1.7). */
export interface FlowMetric {
  id: string;
  label: string;
  group: string;
  help: string;
  kind: "number" | "yes_no";
  /** "base" is the contract's base asset, "price" its quote asset. */
  unit: string;
  params: FlowParam[];
  low: string;
  high: string;
  start: string;
}

/** One condition or group of the document at one bar. `why` says why there is no value. */
export interface RuleCheck { path: string; met: boolean; value: string | null; other: string | null; why: string }

export interface CheckedBar {
  time: string;
  known: string;
  close: string | null;
  complete: boolean;
  in_session: boolean;
  long_entry: boolean;
  long_exit: boolean;
  /** null: the document has no short rules. */
  short_entry: boolean | null;
  short_exit: boolean | null;
}

export interface StrategyCheck {
  strategy: { version_id: string; version: number; name: string; timeframe: Timeframe; dsl: StrategyDsl };
  bars: CheckedBar[];
  /** Start of the bar that `checks` describes. */
  shown: string | null;
  checks: RuleCheck[];
}

export interface RaisedAlert { at: string; title: string; body: string; delivery: "sent" | "held_back" | "no_channel" }

export interface StrategyAlert {
  version_id: string | null;
  version: number | null;
  name: string | null;
  checked: string | null;
  channels: string[];
  throttle_seconds: number;
  raised: RaisedAlert[];
}

export const getFlowConditions = () => apiRequest<FlowMetric[]>("/api/v1/orderflow/strategy-conditions");

export function checkStrategy(instrumentId: string, choice: { versionId: string; bars: number; at: string | null }, signal?: AbortSignal, replay?: string) {
  const query = new URLSearchParams({ version_id: choice.versionId, bars: String(choice.bars) });
  if (choice.at !== null) query.set("at", choice.at);
  return apiRequest<StrategyCheck>(`${figures(instrumentId, replay)}/strategy?${query.toString()}`, { signal });
}

const ALERT = "/api/v1/orderflow/strategy-alert";
export const getStrategyAlert = (signal?: AbortSignal) => apiRequest<StrategyAlert>(ALERT, { signal });
export const saveStrategyAlert = (versionId: string | null) => apiRequest<StrategyAlert>(ALERT, { method: "PUT", body: JSON.stringify({ version_id: versionId }) });
