import { apiRequest } from "./client";

export type ImportKind = "json" | "csv" | "text";
export type ImportMarket = "india" | "forex";
export type ImportConfidence = "exact" | "high" | "medium" | "low" | "none";

export interface ImporterOption {
  name: string;
  label: string;
  required: boolean;
  help: string;
  choices: string[];
}

export interface ImporterInfo {
  id: string;
  name: string;
  kinds: ImportKind[];
  markets: ImportMarket[];
  help: string;
  uses_ai: boolean;
  max_bytes: number;
  example: string;
  /** Extra inputs an analyser asks for; absent or empty for the plain importers. */
  options?: ImporterOption[];
}

export interface ImporterList {
  items: ImporterInfo[];
  limits: { max_bytes: number };
  kinds: ImportKind[];
  markets: ImportMarket[];
  reserved_ids: string[];
}

export interface ImportIssue {
  path: string;
  message: string;
}

export interface ImportResult {
  importer_id: string;
  filename: string;
  valid: boolean;
  dsl_json: Record<string, unknown> | null;
  errors: ImportIssue[];
  notes: string[];
  unmapped: string[];
  confidence: ImportConfidence;
  summary: Record<string, unknown>;
  saved: boolean;
}

export interface ImportRequest {
  kind: ImportKind;
  content: string;
  filename?: string;
  market: ImportMarket;
  options?: Record<string, string>;
}

export type EvidenceStrength = "strong" | "moderate" | "none";
export type CandidateTier = "strong" | "weak" | "none";

export interface TradeDescription {
  count: number;
  long: number;
  short: number;
  first_entry: string;
  last_exit: string;
  trading_days: number;
  holding_minutes: { min: number; median: number; p90: number; max: number };
  same_day: { count: number; all: boolean };
  entries_by_hour_ist: Record<string, number>;
  entries_by_weekday: Record<string, number>;
  wins: number;
  losses: number;
  flat: number;
  win_rate: string;
  median_gain_pct: string | null;
  median_loss_pct: string | null;
}

export interface LevelEvidence {
  found: boolean;
  of: number;
  strength: EvidenceStrength;
  value_pct?: string;
  at_level?: number;
  share?: string;
  beyond?: number;
}

export interface RiskEvidence {
  stop: LevelEvidence;
  target: LevelEvidence;
  reward_ratio?: string;
  time_exit: { found: boolean; strength: EvidenceStrength; time?: string; exits_at_time?: number; of?: number; later?: number };
  session: { found: boolean; earliest_entry?: string; latest_entry?: string; start?: string; end?: string };
  sizing: { found: boolean; median_quantity?: number | string; fixed_quantity?: number | string };
  exit_reasons: Partial<Record<"stop" | "target" | "time" | "other", number>>;
}

export interface TradeCoverage {
  bars: number;
  first_bar: string;
  last_bar: string;
  trades_covered: number;
  trades_not_covered: number;
}

export interface CandidateRow {
  rank: number;
  key: string;
  label: string;
  entries: number;
  matched: number;
  recall: string;
  signals: number;
  unmatched_signals: number;
  precision: string;
  score: string;
  expected_by_chance: string;
  z: string;
  same_bar: number;
  lag_bars: Record<string, number>;
  tier: CandidateTier;
}

export interface SideSearch {
  trades: number;
  compared: number;
  proposed: boolean;
  tier?: CandidateTier;
  reason?: string;
  candidates?: CandidateRow[];
  exit_rule?: CandidateRow;
}

export interface EntrySearch {
  candidates_tried: number;
  max_candidates: number;
  tolerance_bars: number;
  confidence: string;
  confidence_reason: string;
  sides: { long?: SideSearch; short?: SideSearch };
}

/** `summary` of the `trade_history` analyser. `coverage` and `entry_search` are absent when the run stopped early. */
export interface TradeHistorySummary {
  instrument: { id: string; symbol: string };
  timeframe: string;
  rows: number;
  trades: number;
  skipped_rows: number;
  min_trades: number;
  description: TradeDescription;
  risk_evidence?: RiskEvidence;
  coverage?: TradeCoverage;
  entry_search?: EntrySearch;
}

const BASE = "/api/v1/strategy-import";

export const listImporters = (): Promise<ImporterList> => apiRequest(`${BASE}/importers`);

/** Nothing is saved by this call. A refusal arrives as ApiError with the server's own message. */
export const runImporter = (id: string, body: ImportRequest): Promise<ImportResult> =>
  apiRequest(`${BASE}/importers/${encodeURIComponent(id)}/run`, { method: "POST", body: JSON.stringify(body) });
