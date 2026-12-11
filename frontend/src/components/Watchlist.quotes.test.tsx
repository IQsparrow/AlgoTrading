// @vitest-environment jsdom
import { act, cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { apiRequest } from "../api/client";
import type { LiveStatus } from "../api/connections";
import { getInstrumentQuote, type InstrumentQuote } from "../api/market";
import type { Instrument } from "../api/types";
import { WATCHLIST_KEY } from "../lib/watchlistStore";
import { QUOTE_POLL_MS } from "./useInstrumentQuotes";
import { Watchlist } from "./Watchlist";

vi.mock("../api/client", () => ({ apiRequest: vi.fn(), errorMessage: (e: Error) => e.message }));
vi.mock("../api/market", () => ({ getInstrumentQuote: vi.fn() }));

const inst = (id: string, symbol: string, over: Partial<Instrument> = {}): Instrument => ({
  id, symbol, exchange: "NSE", segment: "FUT", name: `${symbol} name`, lot_size: 65, tick_size: "0.1", active: true, ...over,
});
const fut = inst("f1", "NIFTY26DECFUT", { instrument_token: "35001" });
const synth = inst("s1", "SYNTH", { segment: "EQ", instrument_token: null });
const quote = (patch: Partial<InstrumentQuote> = {}): InstrumentQuote => ({
  instrument_id: "f1", exchange: "NFO", token: "35001", ltp: "24510.5", bid: "24510", ask: "24511.25", volume: null, open_interest: null,
  feed_time: "2026-12-12T05:00:00Z", received_at: "2026-12-12T05:00:00Z", age_seconds: 1.23, stale: false, dropped: false, dropped_keys: [], ...patch,
});
const session = (connected: boolean): LiveStatus => ({
  broker_id: "flattrade", restart_needed: false,
  session: connected ? { connected, issued_at: "2026-12-12T03:00:00Z", expires_at: "2099-12-12T18:00:00Z" } : { connected, issued_at: null, expires_at: null },
  feed: { state: connected ? "CONNECTED" : "NO_TOKEN", last_message_at: null, last_message_age_seconds: null, stale: !connected, subscriptions: 0, last_error: "" },
  runner: { owns_lock: false, last_run_at: null, watching: 0, last_error: "", last_summary: {} },
  feed_limits: { stale_seconds: 10, quote_max_age_option_seconds: 10, quote_max_age_future_seconds: 10 },
});

let visibility: DocumentVisibilityState = "visible";
const setVisibility = (next: DocumentVisibilityState) => {
  visibility = next;
  document.dispatchEvent(new Event("visibilitychange"));
};
const flush = () => act(async () => { await vi.advanceTimersByTimeAsync(0); });
const tick = () => act(async () => { await vi.advanceTimersByTimeAsync(QUOTE_POLL_MS); });
const row = (symbol: string) => screen.getByRole("group", { name: `${symbol} quote` });
const quoteCalls = () => vi.mocked(getInstrumentQuote).mock.calls.length;

beforeEach(() => {
  vi.useFakeTimers();
  visibility = "visible";
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => visibility });
  window.localStorage.setItem(WATCHLIST_KEY, JSON.stringify({ version: 1, seeded: true, activeId: "l1", lists: [{ id: "l1", name: "Mine", items: [fut, synth] }] }));
  vi.mocked(apiRequest).mockResolvedValue([]);
  vi.mocked(getInstrumentQuote).mockImplementation(async (id: string) => {
    if (id === "s1") throw new Error("this instrument has no broker token");
    return quote();
  });
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.resetAllMocks();
  window.localStorage.clear();
});

describe("Watchlist live quotes (Markets > Watchlist, fault 5)", () => {
  it("shows LTP, change, bid/ask and tick age per row, a dash for anything not sent, and a compact note", async () => {
    render(<Watchlist selectedId="" onSelect={vi.fn()} liveQuotes session={session(true)} />);
    await flush();
    const live = within(row("NIFTY26DECFUT"));
    expect(live.getByText("24,510.50")).toBeTruthy();
    expect(live.getByText("24,510.00 / 24,511.25")).toBeTruthy();
    expect(live.getByText("1.2 s")).toBeTruthy();
    expect(live.getByText("—")).toBeTruthy(); // change: the route sends no previous close
    const none = within(row("SYNTH"));
    expect(none.getByText("— / —")).toBeTruthy();
    expect(none.getByText("no live quote").getAttribute("title")).toBe("this instrument has no broker token");
    expect(none.queryByText("0")).toBeNull();
  });

  it("refreshes every 2 s, marks a stale quote, stops while hidden and after unmount", async () => {
    const { unmount } = render(<Watchlist selectedId="" onSelect={vi.fn()} liveQuotes session={session(true)} />);
    await flush();
    expect(quoteCalls()).toBe(2);
    vi.mocked(getInstrumentQuote).mockImplementation(async () => quote({ ltp: "24600", stale: true, age_seconds: 31 }));
    await tick();
    expect(quoteCalls()).toBe(4);
    expect(within(row("NIFTY26DECFUT")).getByText("24,600.00")).toBeTruthy();
    expect(within(row("NIFTY26DECFUT")).getByText("stale")).toBeTruthy();
    act(() => setVisibility("hidden"));
    await tick();
    await tick();
    expect(quoteCalls()).toBe(4);
    act(() => setVisibility("visible"));
    await flush();
    expect(quoteCalls()).toBe(6);
    unmount();
    await tick();
    expect(quoteCalls()).toBe(6);
  });

  it("with no broker session: one log-in note, rows say not connected, no polling; resumes after login without a reload", async () => {
    const { rerender } = render(<Watchlist selectedId="" onSelect={vi.fn()} liveQuotes session={session(false)} />);
    await flush();
    await tick();
    expect(quoteCalls()).toBe(0);
    expect(screen.getAllByText(/Not connected, log in/)).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Open Connections" })).toBeTruthy();
    expect(within(row("NIFTY26DECFUT")).getByText("not connected")).toBeTruthy();
    rerender(<Watchlist selectedId="" onSelect={vi.fn()} liveQuotes session={session(true)} />);
    await flush();
    expect(quoteCalls()).toBe(2);
    expect(screen.queryByText(/Not connected, log in/)).toBeNull();
    expect(within(row("NIFTY26DECFUT")).getByText("24,510.50")).toBeTruthy();
  });

  it("the chart's side watchlist asks for no quotes", async () => {
    render(<Watchlist selectedId="" onSelect={vi.fn()} />);
    await flush();
    await tick();
    expect(quoteCalls()).toBe(0);
    expect(screen.queryByRole("group", { name: "NIFTY26DECFUT quote" })).toBeNull();
  });
});
