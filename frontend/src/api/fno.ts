import { apiRequest } from "./client";
import type { ExpiryList, OptionChain } from "./types";

const BASE = "/api/v1/fno";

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

export function getLiveChain(underlying: string, expiry: string): Promise<OptionChain> {
  const query = new URLSearchParams({ underlying, expiry });
  return apiRequest<OptionChain>(`${BASE}/chain/live?${query.toString()}`);
}
