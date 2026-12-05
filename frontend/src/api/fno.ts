import { apiRequest } from "./client";
import type { ExpiryList, OptionChain } from "./types";

const BASE = "/api/v1/fno";

/** The refresh downloads about 7 MB of contract files and can take a couple of minutes. */
export const MASTER_REFRESH_TIMEOUT_MS = 5 * 60 * 1000;

export type UnderlyingKind = "index" | "stock";
export type UnderlyingExchange = "NSE" | "BSE";

/** One F&O underlying from GET /fno/underlyings. */
export interface Underlying {
  key: string;
  display_name: string;
  kind: UnderlyingKind;
  exchange: UnderlyingExchange;
  segment: "NFO" | "BFO";
  active: boolean;
  /** True for the offline sample names that have synthetic prices (the as-of chain works only for them). */
  sample: boolean;
  source: "scrip_master" | "synthetic_sample";
  aliases: string[];
  strike_step: string | null;
  lot_size: number | null;
  spot_instrument_id: string | null;
  spot_symbol: string | null;
  first_seen: string | null;
  last_seen: string | null;
}

export interface UnderlyingPage {
  items: Underlying[];
  total: number;
  limit: number;
  offset: number;
}

export interface UnderlyingQuery {
  search?: string;
  kind?: UnderlyingKind;
  exchange?: UnderlyingExchange;
  /** true: only active names, false: only inactive ones, undefined: both. */
  active?: boolean;
  limit?: number;
  offset?: number;
}

export interface UnderlyingDetail extends Underlying {
  lot_size_today: number | null;
  lot_sizes: { expiry: string; lot_size: number | null }[];
  expiries: { futures: string[]; options: string[] };
  spot_instrument: {
    id: string;
    symbol: string;
    name: string;
    exchange: string;
    segment: string;
    instrument_token: string | null;
    tradable: boolean;
  } | null;
}

export type MasterImportStatus = "ok" | "unchanged" | "failed";

/** One import of one contract file. `counts.rows` is the number of rows read. */
export interface MasterImportRow {
  kind: string;
  label: string;
  status: MasterImportStatus;
  reason: string;
  trigger: "manual" | "daily";
  started_at: string;
  finished_at: string | null;
  snapshot_date: string | null;
  sha256: string;
  size_bytes: number;
  counts: Record<string, unknown>;
}

export interface MasterFile {
  kind: string;
  label: string;
  enabled: boolean;
  latest: MasterImportRow | null;
  last_good: MasterImportRow | null;
}

export interface UnderlyingCount {
  active: number;
  inactive: number;
}

/** GET /fno/master. `underlyings` is keyed like "index:NFO" or "stock:NFO". */
export interface MasterStatus {
  files: MasterFile[];
  underlyings: Record<string, UnderlyingCount>;
  indices: Record<string, number>;
  indices_not_tradable: number;
  contracts_active: number;
  refresh_enabled: boolean;
  refresh_at_ist: string;
}

export type MasterRefreshStatus = MasterImportStatus | "off" | "busy";

/** "off" and "busy" results carry only the first four fields. */
export type MasterRefreshResult = Pick<MasterImportRow, "kind" | "label" | "reason"> &
  Partial<Omit<MasterImportRow, "kind" | "label" | "reason" | "status">> & { status: MasterRefreshStatus };

export interface MasterRefresh {
  results: MasterRefreshResult[];
}

/** Query string for the underlyings list; empty fields are left out. */
export function underlyingsUrl(query: UnderlyingQuery = {}): string {
  const params = new URLSearchParams();
  const text = query.search?.trim();
  if (text) params.set("search", text);
  if (query.kind) params.set("kind", query.kind);
  if (query.exchange) params.set("exchange", query.exchange);
  if (query.active !== undefined) params.set("active", String(query.active));
  params.set("limit", String(query.limit ?? 50));
  if (query.offset) params.set("offset", String(query.offset));
  return `${BASE}/underlyings?${params.toString()}`;
}

export function listUnderlyings(query: UnderlyingQuery = {}, signal?: AbortSignal): Promise<UnderlyingPage> {
  return apiRequest<UnderlyingPage>(underlyingsUrl(query), { signal });
}

export function getUnderlying(key: string): Promise<UnderlyingDetail> {
  return apiRequest<UnderlyingDetail>(`${BASE}/underlyings/${encodeURIComponent(key)}`);
}

export function getMasterStatus(): Promise<MasterStatus> {
  return apiRequest<MasterStatus>(`${BASE}/master`);
}

/** Owner only. Re-downloads the contract files; waits for the whole run. */
export function refreshMaster(): Promise<MasterRefresh> {
  return apiRequest<MasterRefresh>(`${BASE}/master/refresh`, {
    method: "POST",
    signal: AbortSignal.timeout(MASTER_REFRESH_TIMEOUT_MS),
  });
}

/** Weekly and monthly expiries of the synthetic series (read only). */
export async function listSyntheticExpiries(underlying: string): Promise<ExpiryList> {
  const data = await apiRequest<{ underlying: string; expiries: { expiry: string }[] }>(
    `${BASE}/expiries?underlying=${encodeURIComponent(underlying)}`,
  );
  const days = Array.from(new Set(data.expiries.map((e) => e.expiry))).sort();
  return { underlying: data.underlying, expiries: days };
}

/** Expiries of the real option contracts in the scrip master (read only). */
export function listLiveExpiries(underlying: string): Promise<ExpiryList> {
  return apiRequest<ExpiryList>(`${BASE}/live-expiries?underlying=${encodeURIComponent(underlying)}`);
}

export function getSyntheticChain(
  underlying: string,
  expiry: string,
  asOf: string,
): Promise<OptionChain> {
  const query = new URLSearchParams({ underlying, expiry, as_of: asOf });
  return apiRequest<OptionChain>(`${BASE}/chain?${query.toString()}`);
}

export function getLiveChain(
  underlying: string,
  expiry: string,
  strikesEachSide = 10,
): Promise<OptionChain> {
  const query = new URLSearchParams({
    underlying,
    expiry,
    strikes_each_side: String(strikesEachSide),
  });
  return apiRequest<OptionChain>(`${BASE}/chain/live?${query.toString()}`);
}
