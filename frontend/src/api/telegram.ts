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
  /** The user-account reader (D110) adds these; the bot reader may leave them out. */
  linked_chats_only?: boolean;
  max_linked_chats?: number;
  min_poll_seconds?: number;
  /** Shown word for word before the login. */
  warning?: string;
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
  interactive_login?: boolean;
  /** false when the owner switched the account reader off. */
  reader_enabled?: boolean;
}

/** Where the user's half-finished login stands. Never holds a value the user typed. */
export interface TelegramLogin {
  enabled: boolean;
  pending: boolean;
  step: "code" | "password" | "done" | null;
  expires_in_seconds: number;
  tries_left: number;
  next_code_request_in_seconds: number;
}

export type TelegramLoginResult = TelegramLogin & { connection?: TelegramConnection };

/** A group or channel of the user's own account; private chats are never listed. */
export interface TelegramAccountChat {
  chat_id: number;
  title: string;
  kind: string;
  linked: boolean;
}

export interface TelegramStatus {
  enabled: boolean;
  poll_seconds: number;
  max_message_age_seconds: number;
  poller: { running: boolean; owns_lock: boolean; last_run_at: string | null; last_error: string | null };
  connection: TelegramConnection | null;
  links: { total: number; enabled: number };
  log_retention: { days: number; rows: number };
  user_reader_enabled?: boolean;
  user_poll_seconds?: number;
  login?: TelegramLogin;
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
  /** Exactly one of the two is set: a paper deployment, or an MT5 demo bot that takes outside signals. */
  deployment_id: string | null;
  mt5_deployment_id: string | null;
  target: "paper" | "mt5";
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

export const createTelegramLink = (
  body: { chat_id: number; rules: TelegramRules; label?: string; enabled?: boolean } & ({ deployment_id: string } | { mt5_deployment_id: string }),
): Promise<TelegramLink> =>
  apiRequest(`${BASE}/links`, json("POST", body));
export const updateTelegramLink = (id: string, body: Partial<Pick<TelegramLink, "label" | "rules" | "enabled">>): Promise<TelegramLink> =>
  apiRequest(`${BASE}/links/${id}`, json("PATCH", body));
export const deleteTelegramLink = (id: string): Promise<null> => apiRequest(`${BASE}/links/${id}`, json("DELETE"));

export const listTelegramMessages = (linkId: string, limit = 100): Promise<{ items: TelegramMessage[] }> =>
  apiRequest(`${BASE}/links/${linkId}/messages?limit=${limit}`);

/** A dry run: nothing is created. */
export const testTelegramParse = (body: { text: string; rules: TelegramRules; edited?: boolean; forwarded?: boolean }): Promise<ParseTest> =>
  apiRequest(`${BASE}/parse-test`, json("POST", body));

export const getTelegramLogin = (): Promise<TelegramLogin> => apiRequest(`${BASE}/login`);

/** The three values are sent once and never kept by the app. */
export const startTelegramLogin = (body: { api_id: string; api_hash: string; phone: string }): Promise<TelegramLoginResult> =>
  apiRequest(`${BASE}/login/start`, json("POST", body));
export const submitTelegramLoginCode = (code: string): Promise<TelegramLoginResult> => apiRequest(`${BASE}/login/code`, json("POST", { code }));
export const submitTelegramLoginPassword = (password: string): Promise<TelegramLoginResult> => apiRequest(`${BASE}/login/password`, json("POST", { password }));
export const cancelTelegramLogin = (): Promise<null> => apiRequest(`${BASE}/login`, json("DELETE"));

/** Asks Telegram now, on request only. Nothing is stored. */
export const loadTelegramAccountChats = (): Promise<{ items: TelegramAccountChat[] }> => apiRequest(`${BASE}/chats/load`, json("POST"));
