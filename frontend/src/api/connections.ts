import { apiRequest } from "./client";
import type { FlattradeStatus } from "./broker";

/** One entry of a broker's `choices`: a plain value or a value with a label. */
export type BrokerChoice = string | { value: string; label?: string };

export interface BrokerField {
  name: string;
  label: string;
  secret: boolean;
  required: boolean;
  help: string;
  choices: BrokerChoice[] | null;
}

/** GET /api/v1/brokers. What the form is built from; nothing here is a secret. */
export interface BrokerInfo {
  id: string;
  name: string;
  auth: "redirect" | "token";
  capabilities: string[];
  fields: BrokerField[];
  docs_url: string | null;
  notes: string;
  daily_login: boolean;
  data_cost: string;
  orders: boolean;
}

/** A saved connection. Secrets are write-only: only their names come back. */
export interface BrokerConnection {
  id: string;
  broker_id: string;
  broker_name: string;
  label: string;
  config: Record<string, string>;
  secrets_set: string[];
  secrets_readable: boolean;
  is_live: boolean;
  live_since: string | null;
  last_check_at: string | null;
  last_check_ok: boolean | null;
  last_check_message: string | null;
  created_at: string;
}

export interface CreateConnectionBody {
  broker_id: string;
  label: string;
  values: Record<string, string>;
}

export interface UpdateConnectionBody {
  label?: string;
  values?: Record<string, string>;
}

/** `live: true` means the broker itself answered. */
export interface CheckResult {
  ok: boolean;
  message: string;
  live: boolean;
}

/** GET /api/v1/broker/live/status: the broker-neutral live status. */
export type LiveStatus = FlattradeStatus & {
  broker_id: string | null;
  restart_needed: boolean;
};

export interface LiveLoginUrl {
  url: string;
  redirect_url: string | null;
}

const BASE = "/api/v1";

export function listBrokers(): Promise<{ items: BrokerInfo[] }> {
  return apiRequest(`${BASE}/brokers`);
}

export function listConnections(): Promise<{ items: BrokerConnection[] }> {
  return apiRequest(`${BASE}/broker-connections`);
}

export function createConnection(body: CreateConnectionBody): Promise<BrokerConnection> {
  return apiRequest(`${BASE}/broker-connections`, { method: "POST", body: JSON.stringify(body) });
}

export function updateConnection(id: string, body: UpdateConnectionBody): Promise<BrokerConnection> {
  return apiRequest(`${BASE}/broker-connections/${id}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

export function deleteConnection(id: string): Promise<null> {
  return apiRequest(`${BASE}/broker-connections/${id}`, { method: "DELETE" });
}

export function setConnectionLive(id: string, live: boolean): Promise<BrokerConnection> {
  return apiRequest(`${BASE}/broker-connections/${id}/live`, {
    method: "POST",
    body: JSON.stringify({ live }),
  });
}

export function checkConnection(id: string): Promise<CheckResult> {
  return apiRequest(`${BASE}/broker-connections/${id}/check`, { method: "POST" });
}

export function getLiveStatus(): Promise<LiveStatus> {
  return apiRequest(`${BASE}/broker/live/status`);
}

export function getLiveLoginUrl(): Promise<LiveLoginUrl> {
  return apiRequest(`${BASE}/broker/live/login-url`);
}

export function logoutLive(): Promise<unknown> {
  return apiRequest(`${BASE}/broker/live/logout`, { method: "POST" });
}

/** Owner only. Two read-only market-data calls for one instrument: the broker token and its wire exchange (NFO, NSE...). */
export function getLiveDiagnostics(instrumentToken: string, exch: string): Promise<Record<string, unknown>> {
  const query = new URLSearchParams({ instrument_token: instrumentToken, exch });
  return apiRequest(`${BASE}/broker/live/diagnostics?${query.toString()}`);
}
