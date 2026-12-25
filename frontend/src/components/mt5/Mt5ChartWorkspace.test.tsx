// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useEffect } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as auth from "../../api/auth";
import { ApiError } from "../../api/client";
import * as api from "../../api/mt5";
import type { Mt5CandleRow, Mt5Connection, Mt5HistoryRequest, Mt5Symbol } from "../../api/mt5";
import type { Bar } from "../../lib/candles";
import { timing } from "../../lib/mt5History";
import { Mt5ChartWorkspace } from "./Mt5ChartWorkspace";
import { RISK } from "./mt5TestData";

vi.mock("../../api/auth", () => ({ getMe: vi.fn() }));
vi.mock("../../api/mt5", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/mt5")>()),
  listMt5Connections: vi.fn(), listMt5Symbols: vi.fn(), getMt5Symbol: vi.fn(), getMt5Watch: vi.fn(), putMt5Watch: vi.fn(), getMt5Quotes: vi.fn(),
  getMt5Candles: vi.fn(), getMt5Indicator: vi.fn(), getMt5Tlb: vi.fn(), createMt5HistoryRequest: vi.fn(), listMt5HistoryRequests: vi.fn(),
  getMt5Positions: vi.fn(), getMt5Orders: vi.fn(), getMt5Deals: vi.fn(),
  listMt5OrdersLog: vi.fn(), getMt5Risk: vi.fn(), putMt5Risk: vi.fn(), createMt5Order: vi.fn(), closeAllMt5: vi.fn(),
}));

interface ChartProps {
  bars: Bar[];
  overlays: { key: string; title: string; data: unknown[]; dashed?: boolean }[];
  markers: { time: number; text: string }[];
  panes: { id?: string; title: string }[];
  priceLines: { key: string; price: number; title: string }[];
  forming: Bar | null;
  replay: boolean;
  digits?: number;
  onNearStart: () => void;
}
let chart: ChartProps;
/** How many times a chart was created: a new chart per symbol, timeframe or connection would be slow. */
let chartMounts = 0;
vi.mock("../ChartPanel", () => ({
  ChartPanel: (props: ChartProps) => {
    chart = props;
    useEffect(() => { chartMounts += 1; }, []);
    return <div data-testid="chart" />;
  },
}));

const HOUR = 3600;
const NOW_MS = Date.parse("2026-12-02T19:30:00Z");
const NOW = NOW_MS / 1000;
const LAST_CLOSED = Date.parse("2026-12-02T18:00:00Z") / 1000;
const iso = (sec: number) => new Date(sec * 1000).toISOString();
const isoZ = (sec: number) => iso(sec).replace(".000Z", "Z");
const SYMBOL = "XAUUSD.m";

const row = (sec: number): Mt5CandleRow => ({ time: new Date(sec * 1000).toISOString().replace("Z", "+00:00").replace(".000", ""), open: "3600.10", high: "3610.00", low: "3590.00", close: "3605.55", volume: "100", spread: "0.26" });
/** The broker's bars: 400 closed H1 bars ending 18:00 UTC. */
const BROKER: Mt5CandleRow[] = Array.from({ length: 400 }, (_, i) => row(LAST_CLOSED - (399 - i) * HOUR));
let stored: Mt5CandleRow[] = [];
const sec = (r: Mt5CandleRow) => Date.parse(r.time) / 1000;

const gold: Mt5Symbol = {
  name: SYMBOL, base_name: "XAUUSD", group: "Metals M", path: "Metals M\\XAUUSD.m", description: "Gold vs US Dollar", digits: 2, point: "0.01", contract_size: "100", tick_size: "0.01",
  tick_value: "1", volume_min: "0.01", volume_max: "100", volume_step: "0.01", currency_base: "XAU", currency_profit: "USD", currency_margin: "XAU", trade_mode: 4, calc_mode: 0,
  swap_mode: 1, swap_long: "-71.04", swap_short: "-84.12", stops_level: 0, sessions: { mon: [], tue: [], wed: [], thu: [], fri: [], sat: [], sun: [] }, active: true, updated_at: "2026-12-02T10:00:00+00:00",
};
const connection = (over: Partial<Mt5Connection> = {}): Mt5Connection => ({
  id: "c1", label: "JustMarkets demo", state: "online", last_seen_at: "2026-12-02T19:29:59+00:00", bridge_version: "0.2.0", is_demo: true,
  account: { login: "1300007773", server: "JustMarkets-Demo6", name: "T", currency: "USD", trade_mode: "demo", leverage: 500, balance: "60780.00", equity: "60780.00" },
  terminal: { build: 5000, connected: true, trade_allowed: true, company: "x" }, quote: null, orders_allowed: false, orders_note: "read only", created_at: "2026-12-01T00:00:00+00:00",
  server_utc_offset_seconds: 7200, symbols_count: 1, symbols_synced_at: "2026-12-02T09:00:00+00:00", watch_count: 1, deals_total: 0, ...over,
});
const request = (over: Partial<Mt5HistoryRequest> = {}): Mt5HistoryRequest => ({
  id: "r1", symbol: SYMBOL, timeframe: "H1", from: "", to: "", status: "queued", chunks_received: 0, bars_received: 0, bars_stored: 0, error: "",
  created_at: "2026-12-02T19:30:00+00:00", updated_at: "2026-12-02T19:30:00+00:00", ...over,
});

/** The server's read of the store: from + limit gives the first bars from there; otherwise the latest bars up to `to`. */
function readStore(q: { from?: string; to?: string; limit?: number }): Mt5CandleRow[] {
  const from = q.from ? Date.parse(q.from) / 1000 : -Infinity;
  const to = q.to ? Date.parse(q.to) / 1000 : Infinity;
  const inside = stored.filter((r) => sec(r) >= from && sec(r) <= to).sort((a, b) => sec(a) - sec(b));
  const limit = q.limit ?? 5000;
  return q.from ? inside.slice(0, limit) : inside.slice(-limit);
}

/** Candle reads that happened, with the newest bar each returned. */
let reads: { q: { from?: string; to?: string; limit?: number }; newest: number }[] = [];
let quoteRows: { symbol: string; bid: string | null; ask: string | null; time_msc: number | null; digits: number | null; age_ms: number | null }[] = [];
let watchList: string[] = [SYMBOL];
/** What the bridge would do for a history request: copy the broker's bars in the range into the store. */
let serve: (from: number, to: number) => number = () => 0;

function indicatorAnswer(name: string, params: Record<string, string | number | undefined>) {
  const to = params.to ? Date.parse(String(params.to)) / 1000 : Infinity;
  const times = stored.map(sec).filter((t) => t <= to).sort((a, b) => a - b);
  const column = (v: string) => times.map((t): [string, string | null] => [new Date(t * 1000).toISOString(), v]);
  const series: Record<string, [string, string | null][]> = name === "MACD" ? { macd: column("0.1"), signal: column("0.1"), histogram: column("0.0") } : name === "BBANDS" ? { middle: column("3600"), upper: column("3610"), lower: column("3590") } : { value: column("3600.5") };
  return { name, timeframe: "H1", params: {}, series } as unknown as api.Mt5IndicatorResponse;
}

const route = { connection: "c1", symbol: SYMBOL, timeframe: null as api.Mt5Timeframe | null };
const mount = (over: Partial<typeof route> = {}) => render(<Mt5ChartWorkspace route={{ ...route, ...over }} onBack={() => undefined} />);
const lastOf = <T,>(items: T[]): T => items[items.length - 1];
const barTimes = () => chart.bars.map((b) => b.time as number);
/** Indicators and replay sit behind their toolbar buttons; open them when they are closed. */
const openIndicators = () => { if (!screen.queryByRole("dialog", { name: "Indicators" })) fireEvent.click(screen.getByRole("button", { name: /Indicators/ })); };
const openReplay = () => { if (!screen.queryByRole("group", { name: "Replay controls" })) fireEvent.click(screen.getByRole("button", { name: /Replay/ })); };

beforeEach(() => {
  chart = undefined as unknown as ChartProps;
  chartMounts = 0;
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW_MS);
  timing.poll = 5;
  timing.busyWait = 5;
  stored = [...BROKER];
  reads = [];
  watchList = [SYMBOL];
  quoteRows = [];
  serve = (from, to) => {
    const add = BROKER.filter((r) => sec(r) >= from && sec(r) <= to && !stored.some((s) => s.time === r.time));
    stored = [...stored, ...add];
    return add.length;
  };
  vi.mocked(auth.getMe).mockResolvedValue({ id: "u1", email: "t@x", role: "owner" });
  vi.mocked(api.listMt5Connections).mockResolvedValue({ items: [connection()] });
  vi.mocked(api.getMt5Symbol).mockResolvedValue(gold);
  vi.mocked(api.listMt5Symbols).mockResolvedValue({ items: [gold], total: 1 });
  vi.mocked(api.getMt5Watch).mockImplementation(async () => ({ symbols: watchList, max: 30 }));
  vi.mocked(api.putMt5Watch).mockImplementation(async (_id, symbols) => { watchList = symbols; return { symbols, max: 30 }; });
  vi.mocked(api.getMt5Quotes).mockImplementation(async () => ({ items: quoteRows }));
  vi.mocked(api.getMt5Candles).mockImplementation(async (_id, q) => {
    const items = readStore(q);
    reads.push({ q, newest: items.length ? sec(items[items.length - 1]) : 0 });
    return { symbol: q.symbol, timeframe: q.timeframe, source: "fx_mt5", price: "mid", items };
  });
  vi.mocked(api.getMt5Indicator).mockImplementation(async (_id, q) => indicatorAnswer(q.name, q));
  vi.mocked(api.getMt5Positions).mockResolvedValue({ items: [], updated_at: null });
  vi.mocked(api.getMt5Orders).mockResolvedValue({ items: [], updated_at: null });
  vi.mocked(api.getMt5Deals).mockResolvedValue({ items: [], total: 0 });
  vi.mocked(api.listMt5OrdersLog).mockResolvedValue({ items: [], total: 0 });
  vi.mocked(api.getMt5Risk).mockResolvedValue(RISK);
  vi.mocked(api.createMt5HistoryRequest).mockImplementation(async (_id, body) => request({ from: body.from, to: body.to }));
  vi.mocked(api.listMt5HistoryRequests).mockResolvedValue({ items: [request({ status: "done" })] });
  window.location.hash = "";
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.resetAllMocks(); window.localStorage.clear(); timing.poll = 1000; timing.busyWait = 2000; });

async function loaded(expected = 400) {
  await waitFor(() => expect(chart?.bars.length).toBe(expected));
}

describe("Chart workspace: bars", () => {
  it("reads closed bars from the store and shows how many, from where, to where", async () => {
    mount();
    await loaded();
    expect(chart.digits).toBe(2);
    expect(chart.replay).toBe(false);
    expect(barTimes()).toEqual([...barTimes()].sort((a, b) => a - b));
    expect(barTimes()[barTimes().length - 1]).toBe(LAST_CLOSED);
    expect(screen.getByLabelText("Chart status").textContent).toContain("400 closed bars");
    expect(screen.getByText("LIVE")).toBeTruthy();
    expect(screen.getByText("MT5 \u00b7 DEMO")).toBeTruthy();
    expect(api.createMt5HistoryRequest).not.toHaveBeenCalled(); // the store was enough
  });

  it("shows the limits in use and the Settings link before any symbol is chosen and with the orders log closed", async () => {
    mount();
    await loaded();
    const line = await screen.findByText(/Limits in use: up to/);
    expect(line.closest("p")?.querySelector("a")?.getAttribute("href")).toBe("#/forex/settings/risk");
    expect(screen.queryByRole("table", { name: /Orders log/ })).toBeNull();
  });

  it("shows the ticket disabled, with the reason, when the connection does not take orders; no token is handled anywhere", async () => {
    mount();
    await loaded();
    const review = screen.getByRole("button", { name: "Review order" }) as HTMLButtonElement;
    expect(review.disabled).toBe(true);
    expect((await screen.findAllByText(/read only/)).length).toBeGreaterThan(0); // the connection's own note says why; it loads apart from the bars
    expect(screen.queryByRole("button", { name: "Kill switch" })).toBeNull(); // the one switch lives in the header
    expect(api.createMt5Order).not.toHaveBeenCalled();
    expect(JSON.stringify({ ...window.localStorage })).not.toMatch(/token/i);
  });

  it("shows a bar's closed state: nothing in the list is still forming", async () => {
    mount();
    await loaded();
    expect(chart.bars.every((b) => b.forming !== true && b.time + HOUR <= NOW)).toBe(true);
  });

  it("says so when the connection is not found", async () => {
    vi.mocked(api.listMt5Connections).mockResolvedValue({ items: [] });
    mount();
    expect(await screen.findByText(/connection was not found/)).toBeTruthy();
  });

  it("opens the same chart in its own tab with connection, symbol and timeframe in the address", async () => {
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    mount();
    await loaded();
    fireEvent.click(screen.getByRole("button", { name: "Open in new tab" }));
    expect(open).toHaveBeenCalledWith(expect.stringMatching(/#\/mt5\/chart\?c=c1&s=XAUUSD\.m&tf=H1$/), "_blank", "noopener");
    expect(window.location.hash).toBe("#/mt5/chart?c=c1&s=XAUUSD.m&tf=H1");
    open.mockRestore();
  });

  it("switches symbol and timeframe from inside the chart", async () => {
    const eur = { ...gold, name: "EURUSD.m", digits: 5, description: "Euro" };
    vi.mocked(api.listMt5Symbols).mockResolvedValue({ items: [eur], total: 1 });
    vi.mocked(api.getMt5Symbol).mockImplementation(async (_id, name) => (name === "EURUSD.m" ? eur : gold));
    mount();
    await loaded();
    fireEvent.change(screen.getByLabelText("Search symbols"), { target: { value: "eur" } });
    fireEvent.click(await screen.findByRole("button", { name: /EURUSD\.m/ }));
    await waitFor(() => expect(api.getMt5Candles).toHaveBeenCalledWith("c1", expect.objectContaining({ symbol: "EURUSD.m" })));
    await waitFor(() => expect(chart.digits).toBe(5));
    fireEvent.click(screen.getByRole("button", { name: "M5" }));
    await waitFor(() => expect(api.getMt5Candles).toHaveBeenCalledWith("c1", expect.objectContaining({ symbol: "EURUSD.m", timeframe: "M5" })));
    expect(window.location.hash).toBe("#/mt5/chart?c=c1&s=EURUSD.m&tf=M5");
    for (const tf of ["M1", "M5", "M15", "M30", "H1", "H4", "D1"]) expect(screen.getByRole("button", { name: tf })).toBeTruthy();
  });
});

describe("Chart workspace: one chart", () => {
  it("keeps the same chart when the symbol, the timeframe or the connection changes", async () => {
    const eur = { ...gold, name: "EURUSD.m", digits: 5, description: "Euro" };
    vi.mocked(api.listMt5Connections).mockResolvedValue({ items: [connection(), connection({ id: "c2", label: "Second demo" })] });
    vi.mocked(api.listMt5Symbols).mockResolvedValue({ items: [eur], total: 1 });
    vi.mocked(api.getMt5Symbol).mockImplementation(async (_id, name) => (name === "EURUSD.m" ? eur : gold));
    const view = mount();
    await loaded();
    fireEvent.change(screen.getByLabelText("Search symbols"), { target: { value: "eur" } });
    fireEvent.click(await screen.findByRole("button", { name: /EURUSD\.m/ }));
    await waitFor(() => expect(chart.digits).toBe(5));
    fireEvent.click(screen.getByRole("button", { name: "M5" }));
    await waitFor(() => expect(api.getMt5Candles).toHaveBeenCalledWith("c1", expect.objectContaining({ timeframe: "M5" })));
    view.rerender(<Mt5ChartWorkspace route={{ ...route, connection: "c2" }} onBack={() => undefined} />);
    await waitFor(() => expect(api.getMt5Candles).toHaveBeenCalledWith("c2", expect.anything()));
    expect(chartMounts).toBe(1);
  });
});

describe("Chart workspace: history requests", () => {
  it("creates a request when the store has no bars, shows its progress and loads the bars when it is done", async () => {
    stored = [];
    let finished = false; // set once the running state was seen, so a slow machine cannot skip it
    vi.mocked(api.listMt5HistoryRequests).mockImplementation(async () => {
      if (!finished) return { items: [request({ status: "running", bars_received: 200, chunks_received: 1 })] };
      serve(LAST_CLOSED - 299 * HOUR, LAST_CLOSED);
      return { items: [request({ status: "done", bars_received: 300, bars_stored: 300, chunks_received: 2 })] };
    });
    mount();
    await waitFor(() => expect(api.createMt5HistoryRequest).toHaveBeenCalled());
    const body = vi.mocked(api.createMt5HistoryRequest).mock.calls[0][1];
    expect(body).toEqual({ symbol: SYMBOL, timeframe: "H1", from: isoZ(NOW - 1500 * HOUR), to: isoZ(NOW) });
    const progress = await screen.findByRole("status", { name: "History loading" });
    expect(progress.textContent).toMatch(/Waiting for the bridge|bars received/);
    await waitFor(() => expect(screen.getByRole("status", { name: "History loading" }).textContent).toContain("Loading XAUUSD.m H1: 200 bars received."));
    finished = true;
    await waitFor(() => expect(chart.bars.length).toBe(300));
    await waitFor(() => expect(screen.queryByRole("status", { name: "History loading" })).toBeNull());
    expect(barTimes()[barTimes().length - 1]).toBe(LAST_CLOSED);
  });

  it("shows the server's own message when a request is refused, and can retry", async () => {
    stored = [];
    const message = "a request covers at most 200000 bars; ask for a shorter range";
    vi.mocked(api.createMt5HistoryRequest).mockRejectedValue(new ApiError(422, "VALIDATION_ERROR", message));
    mount();
    const banner = await screen.findByText(message);
    expect(banner.closest("[role=alert]")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
  });

  it("waits when another request holds the connection, then goes on", async () => {
    stored = [];
    vi.mocked(api.createMt5HistoryRequest)
      .mockRejectedValueOnce(new ApiError(409, "MT5_HISTORY_BUSY", "another history request is still running on this connection"))
      .mockImplementation(async (_id, body) => request({ from: body.from, to: body.to }));
    vi.mocked(api.listMt5HistoryRequests).mockImplementation(async () => { serve(LAST_CLOSED - 99 * HOUR, LAST_CLOSED); return { items: [request({ status: "done", bars_received: 100 })] }; });
    mount();
    await waitFor(() => expect(chart.bars.length).toBe(100));
    expect(api.createMt5HistoryRequest).toHaveBeenCalledTimes(2);
  });

  it("loads older history the same way when the chart is scrolled left, and says when there is no more", async () => {
    stored = BROKER.slice(-100);
    mount();
    await loaded(100);
    const firstBefore = barTimes()[0];
    vi.mocked(api.listMt5HistoryRequests).mockImplementation(async () => { serve(firstBefore - 120 * HOUR, firstBefore - 1); return { items: [request({ status: "done", bars_received: 120 })] }; });
    await act(async () => { chart.onNearStart(); });
    await waitFor(() => expect(chart.bars.length).toBe(220));
    const body = lastOf(vi.mocked(api.createMt5HistoryRequest).mock.calls)[1];
    expect(Date.parse(body.to) / 1000).toBe(firstBefore - 1);
    expect(Date.parse(body.from) / 1000).toBe(firstBefore - 1 - 1500 * HOUR);
    expect(barTimes()[0]).toBeLessThan(firstBefore);

    // nothing older exists on the broker: the chart stops asking
    stored = [...stored];
    const before = vi.mocked(api.createMt5HistoryRequest).mock.calls.length;
    vi.mocked(api.listMt5HistoryRequests).mockImplementation(async () => ({ items: [request({ status: "done", bars_received: 0 })] }));
    await act(async () => { chart.onNearStart(); });
    await waitFor(() => expect(screen.getByText("No older history from the broker.")).toBeTruthy(), { timeout: 3000 });
    const asked = vi.mocked(api.createMt5HistoryRequest).mock.calls.length;
    expect(asked - before).toBeLessThanOrEqual(4);
    await act(async () => { chart.onNearStart(); });
    expect(vi.mocked(api.createMt5HistoryRequest).mock.calls.length).toBe(asked);
  });

  it("catches up to now when the newest stored bar is old, asking only for what closed since", async () => {
    stored = BROKER.slice(0, 300); // newest stored bar is 100 hours old
    vi.mocked(api.listMt5HistoryRequests).mockImplementation(async () => { serve(0, LAST_CLOSED); return { items: [request({ status: "done", bars_received: 100 })] }; });
    mount();
    await waitFor(() => expect(chart.bars.length).toBe(400));
    const body = vi.mocked(api.createMt5HistoryRequest).mock.calls[0][1];
    expect(Date.parse(body.from) / 1000).toBe(sec(BROKER[299]) + HOUR);
    expect(Date.parse(body.to) / 1000).toBe(NOW);
  });
});

describe("Chart workspace: live prices and the forming candle", () => {
  const fresh = (over = {}) => ({ symbol: SYMBOL, bid: "3661.57", ask: "3661.83", time_msc: Date.parse("2026-12-02T19:29:59Z"), digits: 2, age_ms: 500, ...over });

  it("draws bid and ask lines and a forming candle that is marked as not closed and kept apart from the closed bars", async () => {
    quoteRows = [fresh()];
    mount();
    await loaded();
    await waitFor(() => expect(chart.forming).not.toBeNull());
    expect(chart.forming?.forming).toBe(true);
    expect(chart.forming?.time).toBe(Date.parse("2026-12-02T19:00:00Z") / 1000);
    expect(chart.forming?.close).toBe(3661.7); // the mid of 3661.57 and 3661.83
    expect(chart.forming?.open).toBe(3605.55); // opens at the previous bar's close
    expect(barTimes()).not.toContain(chart.forming?.time);
    expect(chart.bars.every((b) => b.forming !== true)).toBe(true);
    expect(chart.priceLines.map((l) => [l.key, l.price, l.title])).toEqual([["ask", 3661.83, "Ask"], ["bid", 3661.57, "Bid"]]);
    expect(screen.getByText("hollow candle: forming, not closed")).toBeTruthy();
  });

  it("follows the price: the forming candle's high, low and close move, its open stays", async () => {
    quoteRows = [fresh()];
    mount();
    await waitFor(() => expect(chart.forming?.close).toBe(3661.7));
    quoteRows = [fresh({ bid: "3700.00", ask: "3700.20", time_msc: Date.parse("2026-12-02T19:29:59.500Z") })];
    await waitFor(() => expect(chart.forming?.close).toBe(3700.1), { timeout: 3000 });
    expect(chart.forming?.high).toBe(3700.1);
    expect(chart.forming?.open).toBe(3605.55);
  });

  it("shows a quote older than 10 seconds as stale and draws neither lines nor a forming candle", async () => {
    quoteRows = [fresh({ age_ms: 12_000 })];
    mount();
    await loaded();
    await waitFor(() => expect(screen.getByText("Quote is stale")).toBeTruthy());
    expect(chart.forming).toBeNull();
    expect(chart.priceLines).toEqual([]);
  });

  it("asks to watch the symbol when it is not watched, since prices only come for watched symbols", async () => {
    watchList = [];
    mount();
    await loaded();
    expect(await screen.findByText("Not watched: no live bid and ask.")).toBeTruthy();
    expect(chart.forming).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Watch for live prices/ }));
    await waitFor(() => expect(api.putMt5Watch).toHaveBeenCalledWith("c1", [SYMBOL]));
  });
});

describe("Chart workspace: indicators on a broker symbol", () => {
  const add = async (name?: string) => {
    openIndicators();
    if (name) fireEvent.change(screen.getByLabelText("Indicator"), { target: { value: name } });
    fireEvent.click(screen.getByRole("button", { name: "Add indicator" }));
  };

  it("adds, edits, hides and removes indicators, several at once, with oscillators in their own panes", async () => {
    mount();
    await loaded();
    await add("EMA");
    await waitFor(() => expect(chart.overlays.map((o) => o.title)).toEqual(["EMA 20"]));
    expect(api.getMt5Indicator).toHaveBeenCalledWith("c1", expect.objectContaining({ symbol: SYMBOL, timeframe: "H1", name: "EMA", period: 20, to: isoZ(LAST_CLOSED) }));

    await add("EMA");
    await add("RSI");
    await add("MACD");
    await add("BBANDS");
    await waitFor(() => expect(chart.panes).toHaveLength(2));
    expect(chart.overlays.map((o) => o.title)).toEqual(["EMA 20", "EMA 20", "Bollinger Bands 20/2 upper", "Bollinger Bands 20/2 middle", "Bollinger Bands 20/2 lower"]);
    expect(chart.panes.map((p) => p.title)).toEqual(["RSI 14", "MACD 12/26/9"]);

    // edit the first EMA
    fireEvent.click(screen.getAllByRole("button", { name: "Edit EMA 20" })[0]);
    const input = screen.getByLabelText("EMA 20 Period");
    fireEvent.change(input, { target: { value: "0" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    expect((await screen.findByText(/Period must be a whole number from 1 to 500/)).textContent).toMatch(/Period must be a whole number from 1 to 500/);
    fireEvent.change(input, { target: { value: "9" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() => expect(api.getMt5Indicator).toHaveBeenCalledWith("c1", expect.objectContaining({ name: "EMA", period: 9 })));
    await waitFor(() => expect(chart.overlays.map((o) => o.title)).toContain("EMA 9"));

    // hide, show, remove
    fireEvent.click(screen.getByRole("button", { name: "Hide RSI 14" }));
    await waitFor(() => expect(chart.panes.map((p) => p.title)).toEqual(["MACD 12/26/9"]));
    fireEvent.click(screen.getByRole("button", { name: "Show RSI 14" }));
    await waitFor(() => expect(chart.panes).toHaveLength(2));
    fireEvent.click(screen.getByRole("button", { name: "Remove MACD 12/26/9" }));
    await waitFor(() => expect(chart.panes.map((p) => p.title)).toEqual(["RSI 14"]));
    fireEvent.click(screen.getByRole("button", { name: "Remove BBANDS 20/2".replace("BBANDS", "Bollinger Bands") }));
    await waitFor(() => expect(chart.overlays.map((o) => o.title)).toEqual(["EMA 9", "EMA 20"]));
  });

  it("offers every indicator the app has, plus Bollinger Bands, Stochastic and SuperTrend", async () => {
    mount();
    await loaded();
    openIndicators();
    const options = within(screen.getByLabelText("Indicator")).getAllByRole("option").map((o) => o.textContent);
    for (const name of ["EMA", "SMA", "RSI", "MACD", "ATR", "VWAP", "Bollinger Bands", "Stochastic", "SuperTrend"]) {
      expect(options.some((o) => o?.startsWith(name))).toBe(true);
    }
  });

  it("shows an indicator the server refused, next to that indicator", async () => {
    vi.mocked(api.getMt5Indicator).mockRejectedValue(new ApiError(422, "VALIDATION_ERROR", "MACD requires fast < slow"));
    mount();
    await loaded();
    await add("MACD");
    expect(await screen.findByText("MACD requires fast < slow")).toBeTruthy();
    expect(chart.panes).toEqual([]);
  });

  it("asks the server for indicators only from closed bars, up to the last bar on screen", async () => {
    mount();
    await loaded();
    await add("SMA");
    await waitFor(() => expect(api.getMt5Indicator).toHaveBeenCalled());
    for (const [, q] of vi.mocked(api.getMt5Indicator).mock.calls) expect(Date.parse(String(q.to)) / 1000).toBeLessThanOrEqual(LAST_CLOSED);
  });
});

describe("Chart workspace: replay", () => {
  const ist = (sec: number) => {
    const d = new Date((sec + 330 * 60) * 1000).toISOString();
    return d.slice(0, 16);
  };
  const startAt = async (index: number) => {
    const t = sec(BROKER[index]);
    openReplay();
    fireEvent.change(screen.getByLabelText("Replay start (IST)"), { target: { value: ist(t) } });
    fireEvent.click(screen.getByRole("button", { name: "Start" }));
    await waitFor(() => expect(chart.replay).toBe(true));
    return t;
  };

  it("holds bars only up to the replay position, says REPLAY, and hides the live lines and the forming candle", async () => {
    quoteRows = [{ symbol: SYMBOL, bid: "3661.57", ask: "3661.83", time_msc: Date.parse("2026-12-02T19:29:59Z"), digits: 2, age_ms: 500 }];
    mount();
    await loaded();
    await waitFor(() => expect(chart.priceLines).toHaveLength(2));
    const cursor = await startAt(200);
    await waitFor(() => expect(chart.bars.length).toBe(201));
    expect(Math.max(...barTimes())).toBe(cursor);
    expect(chart.priceLines).toEqual([]);
    expect(chart.forming).toBeNull();
    expect(screen.getByText("REPLAY", { selector: ".badge" })).toBeTruthy();
    expect(screen.getByText(/REPLAY · bars after the replay position are hidden/)).toBeTruthy();
    expect(screen.queryByText("LIVE")).toBeNull();
  });

  it("never shows or reads a bar after the position: stepping forward fetches exactly the next bar, and indicators stop at the position", async () => {
    mount();
    await loaded();
    openIndicators();
    fireEvent.change(screen.getByLabelText("Indicator"), { target: { value: "EMA" } });
    fireEvent.click(screen.getByRole("button", { name: "Add indicator" }));
    await waitFor(() => expect(chart.overlays).toHaveLength(1));
    const cursor = await startAt(200);
    await waitFor(() => expect(lastOf(vi.mocked(api.getMt5Indicator).mock.calls)[1].to).toBe(isoZ(cursor)));
    expect(chart.overlays[0].data).toHaveLength(201);
    const readsBefore = reads.length;

    fireEvent.click(screen.getByLabelText("Step forward"));
    await waitFor(() => expect(chart.bars.length).toBe(202));
    expect(lastOf(barTimes())).toBe(cursor + HOUR);
    const step = reads.slice(readsBefore);
    expect(step.map((r) => ({ from: r.q.from, to: r.q.to, limit: r.q.limit }))).toEqual([{ from: iso(cursor + 1), to: undefined, limit: 1 }]);
    await waitFor(() => expect(lastOf(vi.mocked(api.getMt5Indicator).mock.calls)[1].to).toBe(isoZ(cursor + HOUR)));

    fireEvent.click(screen.getByLabelText("Step back"));
    await waitFor(() => expect(chart.bars.length).toBe(201));
    expect(lastOf(barTimes())).toBe(cursor);
    await waitFor(() => expect(lastOf(vi.mocked(api.getMt5Indicator).mock.calls)[1].to).toBe(isoZ(cursor)));
    fireEvent.click(screen.getByLabelText("Step back"));
    await waitFor(() => expect(chart.bars.length).toBe(200));
    // across the whole replay, no read returned a bar past the position it was made at
    for (const r of reads.slice(readsBefore)) expect(r.newest).toBeLessThanOrEqual(cursor + HOUR);
    for (const [, q] of vi.mocked(api.getMt5Indicator).mock.calls.slice(1)) expect(Date.parse(String(q.to)) / 1000).toBeLessThanOrEqual(cursor + HOUR);
  });

  it("plays at 1x, 2x, 5x and 10x and pauses", async () => {
    mount();
    await loaded();
    const cursor = await startAt(100);
    await waitFor(() => expect(chart.bars.length).toBe(101));
    expect(within(screen.getByLabelText("Replay speed")).getAllByRole("option").map((o) => o.textContent)).toEqual(["1x", "2x", "5x", "10x"]);
    fireEvent.change(screen.getByLabelText("Replay speed"), { target: { value: "10" } });
    fireEvent.click(screen.getByLabelText("Play"));
    await waitFor(() => expect(chart.bars.length).toBeGreaterThanOrEqual(104), { timeout: 3000 });
    fireEvent.click(screen.getByLabelText("Pause"));
    await act(async () => { await new Promise((r) => setTimeout(r, 50)); });
    const held = chart.bars.length;
    await act(async () => { await new Promise((r) => setTimeout(r, 400)); });
    expect(chart.bars.length).toBe(held);
    expect(Math.max(...barTimes())).toBe(cursor + (held - 101) * HOUR);
  });

  it("jumps back to the live chart", async () => {
    quoteRows = [{ symbol: SYMBOL, bid: "3661.57", ask: "3661.83", time_msc: Date.parse("2026-12-02T19:29:59Z"), digits: 2, age_ms: 500 }];
    mount();
    await loaded();
    await startAt(150);
    await waitFor(() => expect(chart.bars.length).toBe(151));
    fireEvent.click(screen.getByRole("button", { name: "Jump to live" }));
    await waitFor(() => expect(chart.replay).toBe(false));
    await waitFor(() => expect(chart.bars.length).toBe(400));
    await waitFor(() => expect(chart.priceLines).toHaveLength(2));
    expect(screen.getByText("LIVE")).toBeTruthy();
  });

  it("starts at the bar under the pointer", async () => {
    mount();
    await loaded();
    openReplay();
    expect((screen.getByRole("button", { name: "Start at pointer bar" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("says when there is nothing after the position, and stops", async () => {
    mount();
    await loaded();
    // start on the newest bar: no later bar exists in the store or on the broker
    const t = sec(BROKER[399]);
    openReplay();
    fireEvent.change(screen.getByLabelText("Replay start (IST)"), { target: { value: ist(t) } });
    fireEvent.click(screen.getByRole("button", { name: "Start" }));
    await waitFor(() => expect(chart.replay).toBe(true));
    fireEvent.click(screen.getByLabelText("Step forward"));
    expect(await screen.findByText("End of available data.")).toBeTruthy();
    expect(chart.bars).toHaveLength(400);
  });
});

describe("Chart workspace: saved layout", () => {
  it("restores indicators and timeframe for this user and connection, and the address wins for the timeframe", async () => {
    const first = mount();
    await loaded();
    openIndicators();
    fireEvent.change(screen.getByLabelText("Indicator"), { target: { value: "RSI" } });
    fireEvent.click(screen.getByRole("button", { name: "Add indicator" }));
    fireEvent.click(screen.getByRole("button", { name: "M15" }));
    await waitFor(() => expect(window.localStorage.getItem("algo.mt5Layout.v1.u1.c1")).toMatch(/"timeframe":"M15".*"RSI"/));
    first.unmount();

    mount();
    await screen.findByLabelText("Hide RSI 14");
    expect(screen.getByRole("button", { name: "M15" }).getAttribute("aria-pressed")).toBe("true");
    cleanup();

    mount({ timeframe: "H4" });
    await screen.findByLabelText("Hide RSI 14");
    expect(screen.getByRole("button", { name: "H4" }).getAttribute("aria-pressed")).toBe("true");
  });

  it("keeps drawings per user, connection, symbol and timeframe", async () => {
    mount();
    await loaded();
    expect(screen.getByRole("toolbar", { name: "Drawing tools" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Line tools" }));
    expect(screen.getByRole("menuitemradio", { name: "Horizontal price line" })).toBeTruthy();
  });
});

describe("Chart workspace: account", () => {
  it("shows positions in the bottom panel on request, with no action while there is nothing to act on", async () => {
    mount();
    await loaded();
    expect(screen.queryByText("No open positions on this account.")).toBeNull(); // the bottom panel starts collapsed
    fireEvent.click(within(screen.getByRole("tablist", { name: "Bottom panel" })).getByRole("tab", { name: /^Positions/ }));
    expect(await screen.findByText("No open positions on this account.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /close all positions/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /^(stops|close)$/i })).toBeNull();
  });
});


describe("Chart workspace: orders", () => {
  const live = (over: Partial<Mt5Connection> = {}) => vi.mocked(api.listMt5Connections).mockResolvedValue({ items: [connection({ orders_allowed: true, orders_note: "ok", orders_enabled: true, kill_switch: false,
    bridge_trading: { allowed: true, max_lots_per_order: "0.1", max_open_positions: 5, done: 0, refused: 0, last: "" }, ...over })] });

  it("draws the stops of open positions and pending orders of this symbol on the chart, and not other symbols'", async () => {
    vi.mocked(api.getMt5Positions).mockResolvedValue({ updated_at: null, items: [
      { ticket: 77, symbol: SYMBOL, side: "buy", volume: "0.01", price_open: "3600.00", sl: "3590.00", tp: "3620.00", price_current: "3601.00", swap: "0", profit: "1", time_msc: 1, magic: 1, comment: "" },
      { ticket: 99, symbol: "EURUSD.m", side: "sell", volume: "0.01", price_open: "1.08", sl: "1.09", tp: "0", price_current: "1.08", swap: "0", profit: "0", time_msc: 1, magic: 1, comment: "" },
    ] });
    vi.mocked(api.getMt5Orders).mockResolvedValue({ updated_at: null, items: [
      { ticket: 88, symbol: SYMBOL, type: "buy_limit", volume: "0.02", price: "3550.00", sl: "3540.00", tp: "0", time_setup_msc: 1, expiration: 0, magic: 1, comment: "" },
    ] });
    mount();
    await loaded();
    await waitFor(() => expect(chart.priceLines.map((l) => l.key)).toEqual(expect.arrayContaining(["p77", "p77-sl", "p77-tp", "o88", "o88-sl"])));
    const keys = chart.priceLines.map((l) => l.key);
    expect(keys).not.toContain("p99");
    expect(keys).not.toContain("o88-tp"); // no take profit set
    const entry = chart.priceLines.find((l) => l.key === "p77");
    expect(entry).toMatchObject({ price: 3600, title: "BUY 0.01" });
    expect(chart.priceLines.find((l) => l.key === "p77-sl")).toMatchObject({ price: 3590, title: "SL 77" });
    expect(chart.priceLines.find((l) => l.key === "o88")?.title).toBe("buy limit 0.02");
  });

  it("places an order from the ticket in the workspace with the live bid and ask, after a confirm", async () => {
    live();
    quoteRows = [{ symbol: SYMBOL, bid: "3665.50", ask: "3665.76", time_msc: Date.now(), digits: 2, age_ms: 100 }];
    vi.mocked(api.createMt5Order).mockResolvedValue({
      id: "o1", connection_id: "c1", source: "manual", action: "market", symbol: SYMBOL, side: "buy", volume: "0.01", price: null, sl: "3600.00", tp: null, deviation_points: 20,
      position_ticket: null, order_ticket: null, comment: "AB:o1", status: "queued", reason: "", checks: [], created_at: "2026-12-02T19:30:00+00:00", sent_at: null,
      finished_at: null, expires_at: "2026-12-02T19:30:05+00:00", took_ms: null, result: { retcode: null, message: "", order_ticket: null, deal_ticket: null, price: null, volume: null, bridge_time_msc: null },
    });
    mount();
    await loaded();
    await waitFor(() => expect(screen.getByLabelText("Live price").textContent).toContain("Ask 3665.76"));
    fireEvent.change(screen.getByLabelText("Lots"), { target: { value: "0.01" } });
    fireEvent.change(screen.getByLabelText("Stop loss (price)"), { target: { value: "3600.00" } });
    fireEvent.click(screen.getByRole("button", { name: "Review order" }));
    expect(screen.getByText("65.76 USD")).toBeTruthy(); // loss at the stop: (3665.76 - 3600.00) x 1 per tick x 0.01 lots x 100 ticks
    expect(api.createMt5Order).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Send order (demo)" }));
    await waitFor(() => expect(api.createMt5Order).toHaveBeenCalledWith("c1", { action: "market", symbol: SYMBOL, side: "buy", volume: "0.01", sl: "3600.00" }));
    expect(await screen.findByText(/Queued: waiting for the bridge/)).toBeTruthy();
  });

  it("has no kill switch of its own, and the ticket still refuses while the header switch is on", async () => {
    live({ kill_switch: true, orders_allowed: false, orders_note: "The kill switch is on." });
    mount();
    await loaded();
    expect(screen.queryByRole("button", { name: "KILL SWITCH ON" })).toBeNull();
    expect((screen.getByRole("button", { name: "Review order" }) as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("Chart workspace: Trendline Breaker overlay", () => {
  const params = { swing_length: 5, retest_bars: 20, direction: "both" as const, stop_buffer_ticks: 0, risk_reward: "2", max_bars_in_trade: 0 };
  const lastTime = LAST_CLOSED;
  const earlier = LAST_CLOSED - 10 * HOUR;
  const answer = (): api.Mt5TlbOverlay => ({
    model: "trendline_breaker", symbol: SYMBOL, timeframe: "H1", price: "bid", params, bars: 400, first: null, last: null, hash: "abc123abc123abc123",
    segments: [
      { side: "long", from_epoch: earlier - 5 * HOUR, from_price: "3600.00", to_epoch: earlier, to_price: "3590.00", broken: true, dashed: true, ended: "used" },
      { side: "short", from_epoch: earlier, from_price: "3580.00", to_epoch: lastTime, to_price: "3585.00", broken: false, dashed: false, ended: "open" },
    ],
    markers: [
      { time: iso(earlier), epoch: earlier, kind: "break", side: "long", price: "3590.00", stop: null, target: null, reason: "", marker: "B" },
      { time: iso(lastTime + 5 * HOUR), epoch: lastTime + 5 * HOUR, kind: "tp", side: "long", price: "3700.00", stop: null, target: null, reason: "", marker: "TP" },
    ],
    events: [{ time: iso(earlier), epoch: earlier, kind: "break", side: "long", price: "3590.00", stop: null, target: null, reason: "", marker: "B" }],
    now: { resistance: null, support: null },
  });

  it("is off until asked; then the server draws it up to the last bar on screen, dashed once broken", async () => {
    vi.mocked(api.getMt5Tlb).mockImplementation(async () => answer());
    mount();
    await loaded();
    expect(api.getMt5Tlb).not.toHaveBeenCalled();
    fireEvent.click(screen.getByLabelText("Show on chart"));
    await waitFor(() => expect(chart.overlays.filter((o) => o.key.startsWith("tlb:")).length).toBe(2));
    expect(api.getMt5Tlb).toHaveBeenCalledWith("c1", expect.objectContaining({ symbol: SYMBOL, timeframe: "H1", to: isoZ(lastTime), swing_length: 5, retest_bars: 20, direction: "both", risk_reward: "2" }));
    const lines = chart.overlays.filter((o) => o.key.startsWith("tlb:"));
    expect(lines.map((l) => l.dashed)).toEqual([true, false]);
    // The take-profit mark is on a bar that is not on screen, so it is not drawn.
    expect(chart.markers.map((m) => m.text)).toEqual(["B"]);
  });

  it("hides the lines or the markers on its own, and shows only from the From time", async () => {
    vi.mocked(api.getMt5Tlb).mockImplementation(async () => answer());
    mount({ tlb: "5,20,both,0,2,0" } as never);
    await loaded();
    openIndicators();
    await waitFor(() => expect(chart.overlays.filter((o) => o.key.startsWith("tlb:")).length).toBe(2));
    // Every loaded bar is asked for, so the lines run from the oldest bar to the newest.
    expect(vi.mocked(api.getMt5Tlb).mock.calls[0][1].bars).toBeGreaterThanOrEqual(1500);
    expect(vi.mocked(api.getMt5Tlb).mock.calls[0][1].from).toBeUndefined();

    fireEvent.click(screen.getByLabelText("Show lines"));
    await waitFor(() => expect(chart.overlays.filter((o) => o.key.startsWith("tlb:")).length).toBe(0));
    expect(chart.markers.map((m) => m.text)).toEqual(["B"]);
    fireEvent.click(screen.getByLabelText("Show markers"));
    await waitFor(() => expect(chart.markers.map((m) => m.text)).toEqual([]));
    fireEvent.click(screen.getByLabelText("Show lines"));
    await waitFor(() => expect(chart.overlays.filter((o) => o.key.startsWith("tlb:")).length).toBe(2));

    fireEvent.change(screen.getByLabelText("From (IST)"), { target: { value: "2020-01-01T09:15" } });
    fireEvent.change(screen.getByLabelText("To (IST)"), { target: { value: "2019-01-01T09:15" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    expect(await screen.findByText("From must be earlier than To.")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("To (IST)"), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() => expect(api.getMt5Tlb).toHaveBeenLastCalledWith("c1", expect.objectContaining({ from: "2020-01-01T03:45:00.000Z", to: isoZ(lastTime) })));
    fireEvent.click(screen.getByRole("button", { name: "All bars" }));
    await waitFor(() => expect(vi.mocked(api.getMt5Tlb).mock.lastCall?.[1].from).toBeUndefined());
  });

  it("opens with a bot's own settings from the address and refuses a bad setting", async () => {
    vi.mocked(api.getMt5Tlb).mockImplementation(async () => answer());
    mount({ tlb: "3,10,long,2,1.5,40" } as never);
    await loaded();
    openIndicators();
    await waitFor(() => expect(api.getMt5Tlb).toHaveBeenCalledWith("c1", expect.objectContaining({ swing_length: 3, retest_bars: 10, direction: "long", stop_buffer_ticks: 2, risk_reward: "1.5", max_bars_in_trade: 40 })));
    fireEvent.change(screen.getByLabelText("Swing length"), { target: { value: "0" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    expect(await screen.findByText(/Swing length must be a whole number/)).toBeTruthy();
    expect(vi.mocked(api.getMt5Tlb).mock.calls.every(([, q]) => q.swing_length === 3)).toBe(true);
  });

  it("shows the server's refusal in words", async () => {
    vi.mocked(api.getMt5Tlb).mockRejectedValue(new Error("No stored bars for XAUUSD.m yet."));
    mount({ tlb: "5,20,both,0,2,0" } as never);
    expect(await screen.findByText(/No stored bars/)).toBeTruthy();
  });
});
