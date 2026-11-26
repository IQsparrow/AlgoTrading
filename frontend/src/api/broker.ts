import { apiRequest } from "./client";

/** GET /api/v1/broker/flattrade/status. Never carries the token or the client code (D81). */
export interface FlattradeStatus {
  session: { connected: boolean; issued_at: string | null; expires_at: string | null };
  feed: {
    state: string;
    last_message_at: string | null;
    last_message_age_seconds: number | null;
    stale: boolean;
    subscriptions: number;
    last_error: string;
  };
  runner: {
    owns_lock: boolean;
    last_run_at: string | null;
    watching: number;
    last_error: string;
    last_summary: Record<string, unknown>;
  };
  feed_limits: {
    stale_seconds: number;
    quote_max_age_option_seconds: number;
    quote_max_age_future_seconds: number;
  };
}

export interface LoginUrl {
  url: string;
  redirect_url: string | null;
}

const BASE = "/api/v1/broker/flattrade";

export function getLoginUrl(): Promise<LoginUrl> {
  return apiRequest<LoginUrl>(`${BASE}/login-url`);
}

export function getFlattradeStatus(): Promise<FlattradeStatus> {
  return apiRequest<FlattradeStatus>(`${BASE}/status`);
}

export function logoutFlattrade(): Promise<{ connected: boolean }> {
  return apiRequest<{ connected: boolean }>(`${BASE}/logout`, { method: "POST" });
}
