import { describe, expect, it } from "vitest";
import type { LiveStatus } from "../api/connections";
import type { InstrumentQuote } from "../api/market";
import type { Instrument } from "../api/types";
import {
  CONNECTIONS_HASH, EMPTY, feedReason, pickCurrentFuture, priceText, quoteNote, sessionMissing, sessionState, tickAge, wireExchange,
} from "./brokerSession";

const NOW = new Date("2026-12-12T05:00:00Z"); // 10:30 IST
const status = (session: Partial<LiveStatus["session"]>, feed: Partial<LiveStatus["feed"]> = {}): LiveStatus => ({
  broker_id: "flattrade", restart_needed: false,
  session: { connected: true, issued_at: "2026-12-12T03:00:00Z", expires_at: "2026-12-12T18:00:00Z", ...session },
  feed: { state: "CONNECTED", last_message_at: null, last_message_age_seconds: 1.2, stale: false, subscriptions: 1, last_error: "", ...feed },
  runner: { owns_lock: false, last_run_at: null, watching: 0, last_error: "", last_summary: {} },
  feed_limits: { stale_seconds: 10, quote_max_age_option_seconds: 10, quote_max_age_future_seconds: 10 },
});

describe("sessionState", () => {
  it("connected until an IST time, with the day when it is not today", () => {
    expect(sessionState(status({}), false, NOW)).toMatchObject({ kind: "connected", text: "connected until 23:30 IST", chip: "Session until 23:30", tone: "green" });
    expect(sessionState(status({ expires_at: "2026-12-13T03:00:00Z" }), false, NOW).text).toBe("connected until 13 Dec 08:30 IST");
  });

  it("expired when the feed says so or the expiry has passed", () => {
    expect(sessionState(status({ connected: false, issued_at: null, expires_at: null }, { state: "TOKEN_EXPIRED" }), false, NOW))
      .toMatchObject({ kind: "expired", chip: "Session expired", tone: "red" });
    expect(sessionState(status({ expires_at: "2026-12-12T04:00:00Z" }), false, NOW).kind).toBe("expired");
  });

  it("not logged in today, and unknown before the first answer", () => {
    expect(sessionState(status({ connected: false, issued_at: null, expires_at: null }, { state: "NO_TOKEN" }), false, NOW))
      .toMatchObject({ kind: "none", text: "not logged in today", chip: "Not logged in today" });
    expect(sessionState(null, false, NOW).kind).toBe("unknown");
    expect(sessionState(null, true, NOW).chip).toBe("Session unknown");
  });

  it("screens wait only when the server said there is no session", () => {
    expect(sessionMissing(null, NOW)).toBe(false);
    expect(sessionMissing(status({}), NOW)).toBe(false);
    expect(sessionMissing(status({ connected: false, issued_at: null, expires_at: null }), NOW)).toBe(true);
  });

  it("links to Settings > Connections > Flattrade", () => {
    expect(CONNECTIONS_HASH).toBe("#/india/settings/connections/flattrade");
  });
});

describe("feedReason", () => {
  it("names the reason for each feed state", () => {
    expect(feedReason(status({}, { state: "IDLE" }))).toBe("Live feed not started on the server (LIVE_FEED_ENABLED is off or the server needs a restart)");
    expect(feedReason(status({}, { state: "NO_TOKEN" }))).toBe("waiting for login");
    expect(feedReason(status({}, { state: "BACKOFF" }))).toBe("reconnecting");
    expect(feedReason(status({}, { state: "CONNECTED", stale: true }))).toBe("connected, no ticks");
    expect(feedReason(status({}, { state: "CONNECTED" }))).toBe("connected, last tick 1 s ago");
  });

  it("prefers the reason a newer server sends", () => {
    expect(feedReason(status({}, { state: "IDLE", reason: "The feed is starting." }))).toBe("The feed is starting.");
    expect(feedReason(status({}, { state: "IDLE", reason: "" }))).toMatch(/^Live feed not started/);
  });
});

describe("diagnostics instrument", () => {
  const fut = (expiry: string, token: string | null, exchange = "NSE"): Instrument => ({
    id: expiry, symbol: `NIFTY ${expiry}`, exchange, segment: "FUT", name: "", lot_size: 65, tick_size: "0.1", active: true, expiry_date: expiry, instrument_token: token,
  });

  it("picks the first future with a broker token expiring today or later", () => {
    expect(pickCurrentFuture([fut("2027-01-26", "3"), fut("2026-11-25", "1"), fut("2026-12-29", "2"), fut("2026-12-20", null)], "2026-12-12")?.instrument_token).toBe("2");
    expect(pickCurrentFuture([fut("2026-12-12", "9")], "2026-12-12")?.instrument_token).toBe("9");
    expect(pickCurrentFuture([fut("2026-11-25", "1")], "2026-12-12")).toBeNull();
  });

  it("uses the broker's wire exchange like the server", () => {
    expect(wireExchange(fut("2026-12-29", "2"))).toBe("NFO");
    expect(wireExchange(fut("2026-12-29", "2", "BSE"))).toBe("BFO");
    expect(wireExchange({ segment: "IDX", exchange: "NSE" })).toBe("NSE");
  });
});

describe("watch-list quote cells", () => {
  const quote = (patch: Partial<InstrumentQuote> = {}): InstrumentQuote => ({
    instrument_id: "i1", exchange: "NFO", token: "1", ltp: "24510.5", bid: "24510", ask: "24511", volume: null, open_interest: null,
    feed_time: null, received_at: "2026-12-12T05:00:00Z", age_seconds: 1.23, stale: false, dropped: false, dropped_keys: [], ...patch,
  });

  it("shows a dash for anything missing, never zero", () => {
    expect(priceText(null)).toBe(EMPTY);
    expect(priceText(undefined)).toBe(EMPTY);
    expect(priceText("")).toBe(EMPTY);
    expect(priceText("24510.5")).toBe("24,510.50");
    expect(tickAge(null)).toBe(EMPTY);
    expect(tickAge(1.23)).toBe("1.2 s");
    expect(tickAge(42.6)).toBe("43 s");
  });

  it("gives one short note per row: not connected, stale, no token or the error", () => {
    expect(quoteNote(undefined, true)?.text).toBe("not connected");
    expect(quoteNote({ quote: quote(), error: null }, false)).toBeNull();
    expect(quoteNote({ quote: quote({ stale: true }), error: null }, false)?.text).toBe("stale");
    expect(quoteNote({ quote: quote({ subscribed: false, subscription_note: "all 50 slots are in use" }), error: null }, false))
      .toEqual({ text: "not streamed", title: "all 50 slots are in use" });
    expect(quoteNote({ quote: null, error: "this instrument has no broker token" }, false)?.text).toBe("no live quote");
    expect(quoteNote({ quote: null, error: "not connected to the broker" }, false)?.text).toBe("not connected");
    expect(quoteNote({ quote: null, error: "Invalid Input : jData is not valid json object." }, false))
      .toEqual({ text: "no quote", title: "Invalid Input : jData is not valid json object." });
  });
});
