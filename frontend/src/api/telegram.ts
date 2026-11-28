import { apiRequest } from "./client";

/** Telegram signal reader (B-27, D107). Paper only: a matching message becomes an outside signal. */

export interface TelegramReaderField {
  name: string;
  label: string;
  secret: boolean;
  required: boolean;
  help: string;
}

export interface TelegramReader {
  id: string;
  name: string;
  fields: TelegramReaderField[];
  reads: string;
  interactive_login: boolean;
  docs_url: string | null;
  notes: string;
}

export type ConnectionState = "ok" | "unauthorized" | "conflict" | "unreadable" | "error";

/** The token is write-only: the API never returns it. */
export interface TelegramConnection {
  id: string;
  reader_id: string;
  reader_name: string;
  account_key: string;
  account_name: string;
  secrets_set: string[];
  secrets_readable: boolean;
  state: ConnectionState | string;
  last_error: string | null;
  last_poll_at: string | null;
  last_ok_at: string | null;
  retry_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface TelegramStatus {
  enabled: boolean;
  poll_seconds: number;
  max_message_age_seconds: number;
  poller: { running: boolean; owns_lock: boolean; last_run_at: string | null; last_error: string | null };
  connection: TelegramConnection | null;
  links: { total: number; enabled: number };
  log_retention: { days: number; rows: number };
}

export interface TelegramChat {
  chat_id: number;
  title: string;
  kind: string;
  last_seen_at: string | null;
  links: number;
}

export interface TelegramRules {
  enter_long: string[];
  enter_short: string[];
  exit: string[];
  symbol_words: string[];
  ignore_words: string[];
  count_edited: boolean;
  count_forwarded: boolean;
  ai_parse: boolean;
}

export interface TelegramLink {
  id: string;
  chat_id: number;
  chat_title: string;
  deployment_id: string;
  label: string;
  enabled: boolean;
  rules: TelegramRules;
  status_note: string | null;
  created_at: string;
  updated_at: string;
}

export interface TelegramMessage {
  id: string;
  read_at: string;
  chat_id: number;
  message_id: number;
  edited: boolean;
  forwarded: boolean;
  excerpt: string;
  outcome: string;
  action: string | null;
  detail: string;
  signal_id: string | null;
}

export interface ParseTest {
  outcome: string;
  action: string | null;
  matched: string[];
  detail: string;
  would_create_signal: boolean;
  ai_would_be_asked: boolean;
  signal_created: false;
}

const BASE = "/api/v1/telegram";
const json = (method: string, body?: unknown): RequestInit => (body === undefined ? { method } : { method, body: JSON.stringify(body) });

export const listTelegramReaders = (): Promise<{ items: TelegramReader[] }> => apiRequest(`${BASE}/readers`);
export const getTelegramStatus = (): Promise<TelegramStatus> => apiRequest(`${BASE}/status`);

export const saveTelegramConnection = (readerId: string, values: Record<string, string>): Promise<{ connection: TelegramConnection }> =>
  apiRequest(`${BASE}/connection`, json("PUT", { reader_id: readerId, values }));
export const deleteTelegramConnection = (): Promise<null> => apiRequest(`${BASE}/connection`, json("DELETE"));
export const checkTelegramConnection = (): Promise<{ ok: boolean; message: string; account_name: string }> =>
  apiRequest(`${BASE}/connection/check`, json("POST"));

export const listTelegramChats = (): Promise<{ items: TelegramChat[] }> => apiRequest(`${BASE}/chats`);
export const listTelegramLinks = (): Promise<{ items: TelegramLink[] }> => apiRequest(`${BASE}/links`);

export const createTelegramLink = (body: { chat_id: number; deployment_id: string; rules: TelegramRules; label?: string; enabled?: boolean }): Promise<TelegramLink> =>
  apiRequest(`${BASE}/links`, json("POST", body));
export const updateTelegramLink = (id: string, body: Partial<Pick<TelegramLink, "label" | "rules" | "enabled">>): Promise<TelegramLink> =>
  apiRequest(`${BASE}/links/${id}`, json("PATCH", body));
export const deleteTelegramLink = (id: string): Promise<null> => apiRequest(`${BASE}/links/${id}`, json("DELETE"));

export const listTelegramMessages = (linkId: string, limit = 100): Promise<{ items: TelegramMessage[] }> =>
  apiRequest(`${BASE}/links/${linkId}/messages?limit=${limit}`);

/** A dry run: nothing is created. */
export const testTelegramParse = (body: { text: string; rules: TelegramRules; edited?: boolean; forwarded?: boolean }): Promise<ParseTest> =>
  apiRequest(`${BASE}/parse-test`, json("POST", body));
