import { apiRequest } from "./client";

export interface AiField {
  name: string;
  label: string;
  secret: boolean;
  required: boolean;
  help: string;
  choices: string[] | null;
}

export interface AiModel {
  id: string;
  label: string;
  tier: string;
}

export interface AiProvider {
  id: string;
  name: string;
  fields: AiField[];
  models: AiModel[];
  default_model: string;
  docs_url: string | null;
  notes: string;
}

export interface AiProviders {
  items: AiProvider[];
  use_cases: string[];
  default_monthly_token_budget: number;
}

export interface AiConnection {
  id: string;
  provider_id: string;
  provider_name: string;
  label: string;
  config: Record<string, string | number>;
  secrets_set: string[];
  secrets_readable: boolean;
  is_default: boolean;
  created_at: string;
}

export interface AiUsage {
  month_start: string;
  input_tokens: number;
  output_tokens: number;
  calls: number;
  used_tokens: number;
  budget_tokens: number;
  remaining_tokens: number;
  configured: boolean;
}

/** The tokens one AI call used; every AI response carries it. */
export interface AiCallUsage {
  input_tokens: number;
  output_tokens: number;
  calls: number;
  models: string[];
}

export interface AiConnectionBody {
  provider_id: string;
  label: string;
  secrets: Record<string, string>;
  config: Record<string, string | number>;
}

export interface StrategyDraftRequest {
  idea: string;
  timeframe?: string;
  segment?: "EQ" | "IDX" | "FUT" | "OPT";
}

export interface StrategyDraft {
  valid: boolean;
  dsl_json: Record<string, unknown> | null;
  errors: { path: string; message: string }[];
  notes: string;
  attempts: number;
  refused: boolean;
  saved: false;
  usage: AiCallUsage;
}

export interface BacktestExplanation {
  run_id: string;
  text: string;
  refused: boolean;
  truncated: boolean;
  unverified_numbers: string[];
  trades_omitted: number;
  usage: AiCallUsage;
}

const BASE = "/api/v1/ai";

export const listAiProviders = (): Promise<AiProviders> => apiRequest(`${BASE}/providers`);
export const listAiConnections = (): Promise<{ items: AiConnection[] }> => apiRequest(`${BASE}/connections`);
export const getAiUsage = (): Promise<AiUsage> => apiRequest(`${BASE}/usage`);

export const createAiConnection = (body: AiConnectionBody): Promise<AiConnection> =>
  apiRequest(`${BASE}/connections`, { method: "POST", body: JSON.stringify(body) });

export const updateAiConnection = (
  id: string,
  body: { label?: string; secrets?: Record<string, string>; config?: Record<string, string | number>; is_default?: boolean },
): Promise<AiConnection> => apiRequest(`${BASE}/connections/${id}`, { method: "PATCH", body: JSON.stringify(body) });

export const deleteAiConnection = (id: string): Promise<null> => apiRequest(`${BASE}/connections/${id}`, { method: "DELETE" });

/** Calls the provider and spends tokens. Never saves anything. */
export const draftStrategy = (body: StrategyDraftRequest): Promise<StrategyDraft> =>
  apiRequest(`${BASE}/strategy-draft`, { method: "POST", body: JSON.stringify(body) });

export const explainBacktest = (runId: string, question?: string): Promise<BacktestExplanation> =>
  apiRequest(`${BASE}/explain-backtest`, { method: "POST", body: JSON.stringify({ run_id: runId, ...(question ? { question } : {}) }) });
