import { apiRequest } from "./client";
import type { MarketId } from "../lib/nav";

/** One automation row: a paper deployment (India) or an MT5 bot (Forex). */
export interface HomeAutomation {
  id: string;
  name: string;
  symbol: string;
  where: string;
  mode: string;
  /** India: running | paused. MT5: stopped | starting | running | paused | error. */
  status: string;
  has_position: boolean | null;
}

export interface HomeCurve {
  /** closed_trades: deposits plus closed trades, today live (India). deals: walked back from the balance (MT5). */
  basis: "closed_trades" | "deals";
  points: { day: string; value: string }[];
}

export interface IndiaHome {
  market: "india";
  as_of: string;
  currency: "INR";
  tiles: { equity: string | null; closed_today: string | null; open_positions: number; running: number };
  curve: HomeCurve;
  automation: HomeAutomation[];
  approvals_waiting: number;
  accounts: number;
}

export interface ForexHome {
  market: "forex";
  as_of: string;
  currency: string | null;
  connection_id: string | null;
  connection_label?: string;
  connected: boolean;
  is_demo?: boolean | null;
  tiles: { balance: string | null; equity: string | null; today: string | null; open_positions: number; floating: string | null; running: number };
  curve: HomeCurve;
  automation: HomeAutomation[];
  approvals_waiting: number;
}

export type HomeSummary = IndiaHome | ForexHome;

export function getHome(market: "india"): Promise<IndiaHome>;
export function getHome(market: "forex", connectionId?: string): Promise<ForexHome>;
export function getHome(market: MarketId, connectionId?: string): Promise<HomeSummary>;
export function getHome(market: MarketId, connectionId?: string): Promise<HomeSummary> {
  const picked = connectionId ? `&connection_id=${encodeURIComponent(connectionId)}` : "";
  return apiRequest(`/api/v1/home?market=${market}${picked}`);
}
