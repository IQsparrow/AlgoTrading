import { apiRequest } from "./client";

/** The parts of GET /api/v1/rates the shell reads; the rest is for the Charges and margin screen. */
export interface RatesMeta {
  rates_as_of: string;
  status: "RATES_TO_REVIEW" | "REVIEWED";
  caveat: string;
  rate_set: { version: number; label: string } | null;
}

export function getRates(): Promise<RatesMeta> {
  return apiRequest<RatesMeta>("/api/v1/rates");
}
