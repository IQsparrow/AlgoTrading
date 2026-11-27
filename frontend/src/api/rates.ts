import { apiRequest } from "./client";

/** The parts of GET /api/v1/rates the shell reads; the full shape is RatesFull. */
export interface RatesMeta {
  rates_as_of: string;
  status: "RATES_TO_REVIEW" | "REVIEWED";
  caveat: string;
  rate_set: { version: number; label: string } | null;
}

export type RateValues = Record<string, string | Record<string, string>>;

export interface RateField {
  key: string;
  label: string;
  kind: "amount" | "fraction" | "fraction_map";
  group: "fno" | "equity_intraday" | "margin";
}

export interface RatesFull extends RatesMeta {
  values: RateValues;
  builtin_values: RateValues;
  fields: RateField[];
}

export interface RateSet {
  id: string;
  version: number;
  label: string;
  status: "DRAFT" | "ACTIVE" | "ARCHIVED";
  reviewed: boolean;
  rates_as_of: string;
  note: string;
  values: RateValues;
  created_at: string;
  activated_at: string | null;
}

export interface RateSetBody {
  label: string;
  values: RateValues;
  rates_as_of: string;
  note?: string;
}

const BASE = "/api/v1";

export function getRates(): Promise<RatesMeta> {
  return apiRequest<RatesMeta>(`${BASE}/rates`);
}

export function getRatesFull(): Promise<RatesFull> {
  return apiRequest<RatesFull>(`${BASE}/rates`);
}

export function listRateSets(): Promise<{ items: RateSet[] }> {
  return apiRequest(`${BASE}/rate-sets`);
}

export function createRateSet(body: RateSetBody): Promise<RateSet> {
  return apiRequest(`${BASE}/rate-sets`, { method: "POST", body: JSON.stringify(body) });
}

export function updateRateSet(id: string, body: Partial<RateSetBody>): Promise<RateSet> {
  return apiRequest(`${BASE}/rate-sets/${id}`, { method: "PATCH", body: JSON.stringify(body) });
}

export function deleteRateSet(id: string): Promise<null> {
  return apiRequest(`${BASE}/rate-sets/${id}`, { method: "DELETE" });
}

export function activateRateSet(id: string, reviewed: boolean): Promise<RateSet> {
  return apiRequest(`${BASE}/rate-sets/${id}/activate`, { method: "POST", body: JSON.stringify({ reviewed }) });
}

export function switchToBuiltinRates(): Promise<RatesMeta> {
  return apiRequest(`${BASE}/rate-sets/use-builtin`, { method: "POST" });
}
