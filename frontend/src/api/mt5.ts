import { apiRequest } from "./client";

const BASE = "/api/v1/mt5";

export type Mt5State = "never_seen" | "online" | "offline";

/** Reported by the bridge. Money is text; the bridge never sends a float. */
export interface Mt5Account {
  login: string;
  server: string;
  name?: string;
  currency: string;
  trade_mode: "demo" | "contest" | "real";
  leverage: number;
  balance: string;
  equity: string;
}

export interface Mt5Quote {
  symbol: string;
  bid: string;
  ask: string;
  time_msc: number;
  digits: number;
}

export interface Mt5Terminal {
  build: number;
  connected: boolean;
  trade_allowed: boolean;
  company: string;
}

export interface Mt5Connection {
  id: string;
  label: string;
  state: Mt5State;
  last_seen_at: string | null;
  bridge_version: string;
  /** null until the bridge has checked in once. */
  is_demo: boolean | null;
  account: Mt5Account | null;
  terminal: Mt5Terminal | null;
  quote: Mt5Quote | null;
  orders_allowed: boolean;
  orders_note: string;
  created_at: string;
}

export interface Mt5Created {
  connection: Mt5Connection;
  /** Shown once. Never stored by the app. */
  token: string;
}

export const listMt5Connections = (): Promise<{ items: Mt5Connection[] }> => apiRequest(`${BASE}/connections`);

export const createMt5Connection = (label: string): Promise<Mt5Created> =>
  apiRequest(`${BASE}/connections`, { method: "POST", body: JSON.stringify({ label }) });

export const rotateMt5Token = (id: string): Promise<{ token: string }> =>
  apiRequest(`${BASE}/connections/${encodeURIComponent(id)}/token`, { method: "POST" });

export const deleteMt5Connection = (id: string): Promise<null> =>
  apiRequest(`${BASE}/connections/${encodeURIComponent(id)}`, { method: "DELETE" });
