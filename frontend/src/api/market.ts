import { apiRequest } from "./client";
import type { Instrument } from "./types";

/** GET /api/v1/market/status. */
export interface MarketStatus {
  exchange: string;
  open: boolean;
  trading_day: boolean;
  session_open: string;
  session_close: string;
  now_ist: string;
  closes_at: string | null;
  next_open_at: string | null;
  holiday: string | null;
  holidays_loaded: boolean;
  live_paper_active: boolean;
}

export interface Holiday {
  day: string;
  name: string;
}

export interface HolidayCalendar {
  holidays: Holiday[];
  holidays_loaded: boolean;
}

const BASE = "/api/v1/market";

export function getMarketStatus(): Promise<MarketStatus> {
  return apiRequest<MarketStatus>(`${BASE}/status`);
}

export function getHolidays(): Promise<HolidayCalendar> {
  return apiRequest<HolidayCalendar>(`${BASE}/holidays`);
}

/** Owner only. Replaces the whole list. */
export function putHolidays(body: { holidays: { day: string; name?: string }[] }): Promise<HolidayCalendar> {
  return apiRequest<HolidayCalendar>(`${BASE}/holidays`, { method: "PUT", body: JSON.stringify(body) });
}

/** GET /api/v1/instruments/{id}. */
export function getInstrument(id: string): Promise<Instrument> {
  return apiRequest<Instrument>(`/api/v1/instruments/${id}`);
}

/** GET /api/v1/instruments/{id}/quote: one live quote. Every price is a string or null, never a model price. */
export interface InstrumentQuote {
  instrument_id: string;
  exchange: string;
  token: string;
  ltp: string | null;
  bid: string | null;
  ask: string | null;
  volume: string | null;
  open_interest: string | null;
  /** The exchange's own time of the last tick (UTC ISO), when it sent one. */
  feed_time: string | null;
  received_at: string | null;
  age_seconds: number | null;
  stale: boolean;
  /** True once when this instrument's subscription was dropped to stay under the cap. */
  dropped: boolean;
  dropped_keys: { exchange: string; token: string }[];
  /** Newer servers (I-2F): false when every stream slot was taken and this answer came from one REST quote. */
  subscribed?: boolean;
  subscription_note?: string | null;
}

export function getInstrumentQuote(id: string, signal?: AbortSignal): Promise<InstrumentQuote> {
  return apiRequest<InstrumentQuote>(`/api/v1/instruments/${encodeURIComponent(id)}/quote`, { signal });
}

export interface InstrumentQuery {
  segment?: string;
  underlying?: string;
  expiry?: string;
  q?: string;
  limit?: number;
}

/** GET /api/v1/instruments with only the filters given. */
export function listInstruments(query: InstrumentQuery = {}): Promise<Instrument[]> {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && String(value).trim() !== "") params.set(key, String(value).trim());
  }
  return apiRequest<Instrument[]>(`/api/v1/instruments?${params.toString()}`);
}
