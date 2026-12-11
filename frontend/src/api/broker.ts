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
    /** Newer servers (I-2F): whether the feed supervisor runs, and why the feed is in its state, in words. */
    running?: boolean;
    reason?: string;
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
