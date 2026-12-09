// @vitest-environment jsdom
import { showColumn } from "../ui/tableTestUtils";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../../api/mt5";
import type { Mt5Connection, Mt5Symbol } from "../../api/mt5";
import { Mt5AccountPanel } from "./Mt5AccountPanel";
import { Mt5MarketsScreen } from "./Mt5MarketsScreen";
import { RISK } from "./mt5TestData";

vi.mock("../../api/mt5", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/mt5")>()),
  listMt5Connections: vi.fn(), listMt5Symbols: vi.fn(), getMt5Symbol: vi.fn(), getMt5Watch: vi.fn(), putMt5Watch: vi.fn(), getMt5Quotes: vi.fn(),
  getMt5Positions: vi.fn(), getMt5Orders: vi.fn(), getMt5Deals: vi.fn(),
  listMt5OrdersLog: vi.fn(), getMt5Risk: vi.fn(), putMt5Risk: vi.fn(), createMt5Order: vi.fn(), closeAllMt5: vi.fn(),
}));

const sessions = { mon: [["00:00", "24:00"]], tue: [["00:00", "24:00"]], wed: [["00:00", "24:00"]], thu: [["00:00", "24:00"]], fri: [["00:00", "24:00"]], sat: [], sun: [] } as Mt5Symbol["sessions"];
const symbol = (name: string, group: string, over: Partial<Mt5Symbol> = {}): Mt5Symbol => ({
  name, base_name: name.split(".")[0], group, path: `${group}\\${name}`, description: `${name} description`, digits: 5, point: "0.00001", contract_size: "100000.00000000",
  tick_size: "0.00001", tick_value: "1.00000000", volume_min: "0.01000000", volume_max: "100.00000000", volume_step: "0.01000000", currency_base: "EUR", currency_profit: "USD",
  currency_margin: "EUR", trade_mode: 4, calc_mode: 0, swap_mode: 1, swap_long: "-13.32000000", swap_short: "-3.72000000", stops_level: 0, sessions, active: true,
  updated_at: "2026-12-02T10:00:00+00:00", ...over,
});
const EUR = symbol("EURUSD.m", "Forex M");
const GOLD = symbol("XAUUSD.m", "Metals M", { digits: 2, point: "0.01", contract_size: "100", swap_long: "-71.04", swap_short: "-84.12", description: "Gold vs US Dollar" });
const BTC = symbol("BTCUSD.m", "Crypto M", { digits: 2, point: "0.01", contract_size: "1", description: "<b>Bitcoin</b>" });
const ALL = [BTC, EUR, GOLD];

const conn = (over: Partial<Mt5Connection> = {}): Mt5Connection => ({
  id: "c1", label: "JustMarkets demo", state: "online", last_seen_at: "2026-12-02T10:00:00+00:00", bridge_version: "0.2.0", is_demo: true,
  account: { login: "1300007773", server: "JustMarkets-Demo6", name: "Test", currency: "USD", trade_mode: "demo", leverage: 500, balance: "60780.00", equity: "60780.00" },
  terminal: { build: 5000, connected: true, trade_allowed: true, company: "Just Global Markets" }, quote: null, orders_allowed: false, orders_note: "read only",
  created_at: "2026-12-01T00:00:00+00:00", server_utc_offset_seconds: 7200, symbols_count: 3, symbols_synced_at: "2026-12-02T09:00:00+00:00", watch_count: 0, deals_total: 0, ...over,
});

function mockSymbols() {
  vi.mocked(api.listMt5Symbols).mockImplementation(async (_id, q = {}) => {
    const text = (q.search ?? "").toLowerCase();
    const items = ALL.filter((s) => (q.group ? s.group === q.group : true) && (text === "" || s.name.toLowerCase().includes(text) || s.description.toLowerCase().includes(text)));
    return { items: items.slice(q.offset ?? 0, (q.offset ?? 0) + (q.limit ?? 100)), total: items.length };
  });
  vi.mocked(api.getMt5Symbol).mockImplementation(async (_id, name) => ALL.find((s) => s.name === name) ?? symbol(name, "Other"));
}

beforeEach(() => {
  mockSymbols();
  vi.mocked(api.listMt5Connections).mockResolvedValue({ items: [conn()] });
  vi.mocked(api.getMt5Watch).mockResolvedValue({ symbols: [], max: 30 });
  vi.mocked(api.getMt5Quotes).mockResolvedValue({ items: [] });
  vi.mocked(api.listMt5OrdersLog).mockResolvedValue({ items: [], total: 0 });
  vi.mocked(api.getMt5Risk).mockResolvedValue(RISK);
  vi.mocked(api.getMt5Positions).mockResolvedValue({ items: [], updated_at: null });
  vi.mocked(api.getMt5Orders).mockResolvedValue({ items: [], updated_at: null });
  vi.mocked(api.getMt5Deals).mockResolvedValue({ items: [], total: 0 });
  window.location.hash = "";
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.resetAllMocks(); window.localStorage.clear(); });

const symbolsTable = () => screen.findByRole("region", { name: "Broker symbols" });

describe("Markets: symbol table", () => {
  it("lists the broker's symbols with their settings, as plain text, and today's hours", async () => {
    render(<Mt5MarketsScreen userId="u1" />);
    const table = within(await symbolsTable());
    await table.findByText("EURUSD.m");
    expect(table.getByText("Gold vs US Dollar")).toBeTruthy();
    expect(table.getByText("<b>Bitcoin</b>")).toBeTruthy(); // outside text is not rendered as markup
    expect(table.getAllByText("100000").length).toBeGreaterThan(0); // contract size without trailing zeros
    expect(table.getAllByText("0.01 / 0.01 / 100").length).toBeGreaterThan(0);
    expect(table.getByText("-71.04 / -84.12")).toBeTruthy();
    expect(table.getAllByText(/^(All day|\d\d:\d\d-\d\d:\d\d|Closed today)/).length).toBeGreaterThan(0);
  });

  it("shows the connection state, the account line and a DEMO badge", async () => {
    render(<Mt5MarketsScreen userId="u1" />);
    const line = within(await screen.findByLabelText("Connection status"));
    expect(line.getByText("Online")).toBeTruthy();
    expect(line.getByText("DEMO")).toBeTruthy();
    expect(line.getByText(/1300007773 · JustMarkets-Demo6 · USD · 1:500/)).toBeTruthy();
    expect(screen.getByText("MT5 \u00b7 DEMO")).toBeTruthy();
  });

  it("searches by name or description after a short pause, and by group", async () => {
    render(<Mt5MarketsScreen userId="u1" />);
    await symbolsTable();
    fireEvent.change(screen.getByLabelText("Search"), { target: { value: "gold" } });
    await waitFor(() => expect(api.listMt5Symbols).toHaveBeenCalledWith("c1", expect.objectContaining({ search: "gold", limit: 25, offset: 0, active: true })));
    const table = within(await symbolsTable());
    await waitFor(() => expect(table.queryByText("EURUSD.m")).toBeNull());
    expect(table.getByText("XAUUSD.m")).toBeTruthy();

    fireEvent.change(screen.getByLabelText("Search"), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText("Group"), { target: { value: "Forex M" } });
    await waitFor(() => expect(api.listMt5Symbols).toHaveBeenCalledWith("c1", expect.objectContaining({ group: "Forex M" })));
    await waitFor(() => expect(within(screen.getByRole("region", { name: "Broker symbols" })).queryByText("XAUUSD.m")).toBeNull());
    expect(screen.getByRole("option", { name: /Metals M \(1\)/ })).toBeTruthy();
  });

  it("pages the table and shows an empty state when nothing matches", async () => {
    render(<Mt5MarketsScreen userId="u1" />);
    await symbolsTable();
    expect(await screen.findByText(/Page 1 of 1 · 3 symbols/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Search"), { target: { value: "zzz" } });
    expect(await screen.findByText("No symbols match.")).toBeTruthy();
  });

  it("opens the details drawer with every stored setting", async () => {
    render(<Mt5MarketsScreen userId="u1" />);
    await symbolsTable();
    fireEvent.click(await screen.findByRole("button", { name: "Details of XAUUSD.m" }));
    const drawer = within(await screen.findByRole("dialog", { name: "XAUUSD.m settings" }));
    for (const label of ["Base name", "Path", "Digits", "Point", "Contract size", "Tick size", "Tick value", "Lot minimum", "Lot step", "Lot maximum", "Trade mode", "Calculation mode", "Swap mode", "Swap long", "Swap short", "Stops level (points)"]) {
      expect(drawer.getByText(label)).toBeTruthy();
    }
    expect(drawer.getByText("Full access (4)")).toBeTruthy();
    expect(drawer.getByText("In points (1)")).toBeTruthy();
    expect(drawer.getByLabelText("Trading sessions").textContent).toContain("00:00-24:00");
  });

  it("opens a symbol in the chart workspace, here or in its own tab", async () => {
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    render(<Mt5MarketsScreen userId="u1" />);
    await symbolsTable();
    fireEvent.click(await screen.findByRole("button", { name: "Open XAUUSD.m in a new tab" }));
    expect(open).toHaveBeenCalledWith(expect.stringContaining("#/mt5/chart?c=c1&s=XAUUSD.m&tf=H1"), "_blank", "noopener");
    fireEvent.click(screen.getAllByRole("button", { name: "XAUUSD.m" })[0]);
    expect(window.location.hash).toBe("#/mt5/chart?c=c1&s=XAUUSD.m&tf=H1");
    open.mockRestore();
  });
});

describe("Markets: connection picker", () => {
  it("remembers the last connection per user", async () => {
    vi.mocked(api.listMt5Connections).mockResolvedValue({ items: [conn(), conn({ id: "c2", label: "Second" })] });
    const first = render(<Mt5MarketsScreen userId="u1" />);
    await symbolsTable();
    fireEvent.change(screen.getByLabelText("Connection"), { target: { value: "c2" } });
    await waitFor(() => expect(api.listMt5Symbols).toHaveBeenCalledWith("c2", expect.anything()));
    expect(window.localStorage.getItem("algo.mt5LastConnection.v1.u1")).toBe("c2");
    first.unmount();
    render(<Mt5MarketsScreen userId="u1" />);
    await waitFor(() => expect((screen.getByLabelText("Connection") as HTMLSelectElement).value).toBe("c2"));
    cleanup();
    render(<Mt5MarketsScreen userId="u2" />);
    await waitFor(() => expect((screen.getByLabelText("Connection") as HTMLSelectElement).value).toBe("c1"));
  });

  it("says when the bridge is offline or has never checked in", async () => {
    vi.mocked(api.listMt5Connections).mockResolvedValue({ items: [conn({ state: "offline" })] });
    render(<Mt5MarketsScreen userId="u1" />);
    expect(await screen.findByText(/bridge is offline/)).toBeTruthy();
    cleanup();
    vi.mocked(api.listMt5Connections).mockResolvedValue({ items: [conn({ state: "never_seen", account: null, is_demo: null, symbols_count: 0, last_seen_at: null })] });
    render(<Mt5MarketsScreen userId="u1" />);
    expect(await screen.findByText(/has not checked in yet/)).toBeTruthy();
  });

  it("shows an empty state when there is no connection", async () => {
    vi.mocked(api.listMt5Connections).mockResolvedValue({ items: [] });
    render(<Mt5MarketsScreen userId="u1" />);
    expect(await screen.findByText(/No MT5 connections yet/)).toBeTruthy();
  });
});

describe("Markets: watch list", () => {
  it("adds and removes a symbol with the star", async () => {
    vi.mocked(api.putMt5Watch).mockImplementation(async (_id, symbols) => ({ symbols, max: 30 }));
    render(<Mt5MarketsScreen userId="u1" />);
    await symbolsTable();
    fireEvent.click(await screen.findByRole("button", { name: "Add XAUUSD.m to the watch list" }));
    await waitFor(() => expect(api.putMt5Watch).toHaveBeenCalledWith("c1", ["XAUUSD.m"]));
    const remove = await screen.findByRole("button", { name: "Remove XAUUSD.m from the watch list" });
    expect(remove.getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByText("Watch list: 1 of 30")).toBeTruthy();
    fireEvent.click(remove);
    await waitFor(() => expect(api.putMt5Watch).toHaveBeenLastCalledWith("c1", []));
  });

  it("refuses a 31st symbol, says why, and sends nothing", async () => {
    const thirty = Array.from({ length: 30 }, (_, i) => `W${i}.m`);
    vi.mocked(api.getMt5Watch).mockResolvedValue({ symbols: thirty, max: 30 });
    render(<Mt5MarketsScreen userId="u1" />);
    await symbolsTable();
    expect(await screen.findByText("Watch list: 30 of 30")).toBeTruthy();
    fireEvent.click(await screen.findByRole("button", { name: "Add XAUUSD.m to the watch list" }));
    expect((await screen.findByText(/watch list is full \(30 symbols\)/))).toBeTruthy();
    expect(api.putMt5Watch).not.toHaveBeenCalled();
  });

  it("puts the list back and shows the server's words when saving is refused", async () => {
    const { ApiError } = await import("../../api/client");
    vi.mocked(api.putMt5Watch).mockRejectedValue(new ApiError(422, "VALIDATION_ERROR", "some symbols do not exist or are not active on this connection"));
    render(<Mt5MarketsScreen userId="u1" />);
    await symbolsTable();
    fireEvent.click(await screen.findByRole("button", { name: "Add XAUUSD.m to the watch list" }));
    expect(await screen.findByText(/some symbols do not exist/)).toBeTruthy();
    expect(screen.getByText("Watch list: 0 of 30")).toBeTruthy();
  });

  it("shows live bid, ask, spread in points and age, and marks a quote older than 10 seconds as stale", async () => {
    vi.mocked(api.getMt5Watch).mockResolvedValue({ symbols: ["XAUUSD.m", "EURUSD.m", "BTCUSD.m"], max: 30 });
    vi.mocked(api.getMt5Quotes).mockResolvedValue({
      items: [
        { symbol: "XAUUSD.m", bid: "3661.57", ask: "3661.83", time_msc: 1, digits: 2, age_ms: 400 },
        { symbol: "EURUSD.m", bid: "1.08364", ask: "1.08372", time_msc: 1, digits: 5, age_ms: 12_500 },
        { symbol: "BTCUSD.m", bid: null, ask: null, time_msc: null, digits: null, age_ms: null },
      ],
    });
    render(<Mt5MarketsScreen userId="u1" />);
    const panel = within(await screen.findByRole("region", { name: "Watched symbols" }));
    const gold = (await panel.findByText("3661.57")).closest("tr")!;
    expect(within(gold).getByText("3661.83")).toBeTruthy();
    await waitFor(() => expect(within(gold).getByText("26")).toBeTruthy()); // 0.26 / 0.01 points
    expect(within(gold).getByText("400 ms")).toBeTruthy();
    expect(within(gold).queryByText(/stale/)).toBeNull();
    const eur = panel.getByText("1.08364").closest("tr")!;
    await waitFor(() => expect(within(eur).getByText("8")).toBeTruthy());
    expect(within(eur).getByText(/13 s · stale/)).toBeTruthy();
    expect(panel.getByText("No quote yet")).toBeTruthy();
  });

  it("polls once a second, and not while the browser tab is hidden", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(api.getMt5Watch).mockResolvedValue({ symbols: ["XAUUSD.m"], max: 30 });
    render(<Mt5MarketsScreen userId="u1" />);
    await act(async () => { await vi.advanceTimersByTimeAsync(100); });
    const calls = () => vi.mocked(api.getMt5Quotes).mock.calls.length;
    const before = calls();
    expect(before).toBeGreaterThan(0);
    await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    expect(calls() - before).toBeGreaterThanOrEqual(2);
    expect(calls() - before).toBeLessThanOrEqual(4);
    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "hidden" });
    const hidden = calls();
    await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    expect(calls()).toBe(hidden);
    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "visible" });
  });
});

describe("Account panel (read-only)", () => {
  const account = conn();

  it("shows empty states for positions, pending orders and history", async () => {
    render(<Mt5AccountPanel connection={account} />);
    expect(await screen.findByText("No open positions on this account.")).toBeTruthy();
    expect(screen.getAllByText("60,780.00 USD", { selector: "dd" })).toHaveLength(2); // balance and equity
    fireEvent.click(screen.getByRole("tab", { name: /Pending orders/ }));
    expect(await screen.findByText("No pending orders on this account.")).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "History" }));
    expect(await screen.findByText("No deals in this range.")).toBeTruthy();
  });

  it("shows positions, pending orders and deals, with IST times and the UTC time on hover", async () => {
    vi.mocked(api.getMt5Positions).mockResolvedValue({
      items: [
        { ticket: 11, symbol: "XAUUSD.m", side: "buy", volume: "0.10000000", price_open: "3650.10", sl: "3600.00", tp: "0", price_current: "3661.70", swap: "-0.50", profit: "11.60", time_msc: Date.UTC(2026, 11, 2, 9, 30), magic: 0, comment: "by hand" },
        { ticket: 12, symbol: "EURUSD.m", side: "sell", volume: "0.02", price_open: "1.08400", sl: "0", tp: "0", price_current: "1.08364", swap: "0.00", profit: "-2.40", time_msc: Date.UTC(2026, 11, 2, 8, 0), magic: 0, comment: "" },
      ],
      updated_at: "2026-12-02T10:00:00+00:00",
    });
    vi.mocked(api.getMt5Orders).mockResolvedValue({
      items: [{ ticket: 21, symbol: "EURUSD.m", type: "buy_limit", volume: "0.10", price: "1.07000", sl: "0", tp: "0", time_setup_msc: Date.UTC(2026, 11, 2, 7, 0), expiration: 0, magic: 0, comment: "" }],
      updated_at: "2026-12-02T10:00:00+00:00",
    });
    vi.mocked(api.getMt5Deals).mockResolvedValue({
      items: [{ ticket: 5, order: 6, position_id: 7, symbol: "XAUUSD.m", type: "sell", entry: "out", volume: "5", price: "4148.33", commission: "0", swap: "0", profit: "-840", time_msc: Date.UTC(2026, 9, 14, 3, 0), magic: 0, comment: "" }],
      total: 72,
    });
    render(<Mt5AccountPanel connection={conn({ deals_total: 72 })} />);
    const positions = within(await screen.findByRole("region", { name: "Open positions" }));
    showColumn("Open positions", "Opened");
    const gold = (await positions.findByText("XAUUSD.m")).closest("tr")!;
    expect(within(gold).getByText("BUY")).toBeTruthy();
    expect(within(gold).getByText("0.1")).toBeTruthy();
    expect(within(gold).getByText("11.60")).toBeTruthy();
    const time = gold.querySelector("time")!;
    expect(time.textContent).toContain("IST");
    expect(time.getAttribute("title")).toContain("09:30:00 UTC");
    expect(positions.getAllByText("--").length).toBeGreaterThan(0); // no take profit
    expect(screen.getByText("Open profit")).toBeTruthy();

    fireEvent.click(screen.getByRole("tab", { name: /Pending orders \(1\)/ }));
    const orders = within(await screen.findByRole("region", { name: "Pending orders" }));
    expect(orders.getByText("BUY LIMIT")).toBeTruthy();
    expect(orders.getByText("1.07000")).toBeTruthy();

    fireEvent.click(screen.getByRole("tab", { name: "History" }));
    const deals = within(await screen.findByRole("region", { name: "Deal history" }));
    expect(await deals.findByText("4148.33")).toBeTruthy();
    expect(screen.getByText(/72 deals of 72 on the account/)).toBeTruthy();
    expect(screen.getByText("Page 1 of 2")).toBeTruthy();
  });

  it("reads deals for the chosen IST date range", async () => {
    render(<Mt5AccountPanel connection={account} />);
    fireEvent.click(await screen.findByRole("tab", { name: "History" }));
    fireEvent.change(await screen.findByLabelText("History from (IST)"), { target: { value: "2026-12-01" } });
    fireEvent.change(screen.getByLabelText("History to (IST)"), { target: { value: "2026-12-02" } });
    await waitFor(() => expect(api.getMt5Deals).toHaveBeenLastCalledWith("c1", { from: "2026-11-30T18:30:00.000Z", to: "2026-12-02T18:29:59.000Z", limit: 50, offset: 0 }));
  });

  it("shows margin level only when the bridge reports it, and says so when the account is unknown", async () => {
    const { rerender } = render(<Mt5AccountPanel connection={conn({ account: { ...account.account!, margin: "100.00", margin_free: "60680.00", margin_level: "60780.00" } })} />);
    expect(await screen.findByText("Margin level")).toBeTruthy();
    rerender(<Mt5AccountPanel connection={account} />);
    expect(screen.queryByText("Margin level")).toBeNull();
    rerender(<Mt5AccountPanel connection={conn({ account: null, is_demo: null })} />);
    expect(screen.getByText("The bridge has not reported the account yet.")).toBeTruthy();
  });

  it("has no control that can place, change or close an order", async () => {
    render(<Mt5AccountPanel connection={account} />);
    await screen.findByText("No open positions on this account.");
    expect(screen.queryByRole("button", { name: /buy|sell|order|close|modify|trade/i })).toBeNull();
    expect(screen.queryByRole("textbox", { name: /lot|volume|stop|take/i })).toBeNull();
  });
});


describe("Markets: order ticket", () => {
  it("opens a ticket for the chosen symbol with its live price from the watch list", async () => {
    vi.mocked(api.listMt5Connections).mockResolvedValue({ items: [conn({ orders_allowed: true, orders_note: "ok", orders_enabled: true, kill_switch: false,
      bridge_trading: { allowed: true, max_lots_per_order: "0.1", max_open_positions: 5, done: 0, refused: 0, last: "" } })] });
    vi.mocked(api.getMt5Watch).mockResolvedValue({ symbols: ["EURUSD.m"], max: 30 });
    vi.mocked(api.getMt5Quotes).mockResolvedValue({ items: [{ symbol: "EURUSD.m", bid: "1.08012", ask: "1.08020", time_msc: Date.now(), digits: 5, age_ms: 100 }] });
    render(<Mt5MarketsScreen userId="u1" />);
    const table = within(await symbolsTable());
    fireEvent.click(await table.findByRole("button", { name: "Trade EURUSD.m" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByRole("region", { name: "Order ticket" })).toBeTruthy();
    await waitFor(() => expect(dialog.getByLabelText("Live price").textContent).toContain("Ask 1.08020"));
    expect(dialog.getAllByText("DEMO").length).toBeGreaterThan(0);
    fireEvent.change(dialog.getByLabelText("Lots"), { target: { value: "0.01" } });
    fireEvent.change(dialog.getByLabelText("Stop loss (price)"), { target: { value: "1.07900" } });
    expect((dialog.getByRole("button", { name: "Review order" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("has no kill switch of its own and disables the ticket when orders are off", async () => {
    render(<Mt5MarketsScreen userId="u1" />);
    await symbolsTable();
    expect(screen.queryByRole("button", { name: "Kill switch" })).toBeNull();
    const table = within(await symbolsTable());
    fireEvent.click(await table.findByRole("button", { name: "Trade EURUSD.m" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect((dialog.getByRole("button", { name: "Review order" }) as HTMLButtonElement).disabled).toBe(true);
    expect(dialog.getAllByText(/read only/).length).toBeGreaterThan(0);
  });
});
