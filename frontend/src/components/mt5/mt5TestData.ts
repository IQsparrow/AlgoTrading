import type { Mt5OrderRecord, Mt5Risk } from "../../api/mt5";

/** Test data for the orders screens (docs/29 section 12). */
export const RISK: Mt5Risk = {
  max_lots_per_order: "0.1", max_open_positions: 3, max_total_lots: "0.3", daily_loss_limit: null, effective_daily_loss_limit: "200.00",
  daily_loss_is_default: true, day_start_balance: "10000.00", loss_today: "0.00", require_stop: true, kill_switch: false, allowed_symbols: null,
  effective_allowed_symbols: ["EURUSD.m", "XAUUSD.m"], updated_at: null,
  defaults: { max_lots_per_order: "0.10", max_open_positions: 3, max_total_lots: "0.30", daily_loss_percent: "2" },
};

export const orderRecord = (over: Partial<Mt5OrderRecord> = {}): Mt5OrderRecord => ({
  id: "o1aaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", connection_id: "c1", source: "manual", action: "market", symbol: "EURUSD.m", side: "buy", volume: "0.01", price: null,
  sl: "1.07900", tp: "1.08300", deviation_points: 20, position_ticket: null, order_ticket: null, comment: "AB:o1aaaaaaaaaa", status: "queued", reason: "",
  checks: [{ name: "server_switch", ok: true, detail: "orders are switched on at the server" }],
  result: { retcode: null, message: "", order_ticket: null, deal_ticket: null, price: null, volume: null, bridge_time_msc: null },
  created_at: "2026-12-02T19:30:00+00:00", sent_at: null, finished_at: null, expires_at: "2026-12-02T19:30:05+00:00", took_ms: null, ...over,
});
