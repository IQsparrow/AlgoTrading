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
