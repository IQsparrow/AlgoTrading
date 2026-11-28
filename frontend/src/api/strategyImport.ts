import { apiRequest } from "./client";

export type ImportKind = "json" | "csv" | "text";
export type ImportMarket = "india" | "forex";
export type ImportConfidence = "exact" | "high" | "medium" | "low" | "none";

export interface ImporterInfo {
  id: string;
  name: string;
  kinds: ImportKind[];
  markets: ImportMarket[];
  help: string;
  uses_ai: boolean;
  max_bytes: number;
  example: string;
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
}

const BASE = "/api/v1/strategy-import";

export const listImporters = (): Promise<ImporterList> => apiRequest(`${BASE}/importers`);

/** Nothing is saved by this call. A refusal arrives as ApiError with the server's own message. */
export const runImporter = (id: string, body: ImportRequest): Promise<ImportResult> =>
  apiRequest(`${BASE}/importers/${encodeURIComponent(id)}/run`, { method: "POST", body: JSON.stringify(body) });
