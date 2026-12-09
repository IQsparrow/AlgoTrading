/** @vitest-environment jsdom */
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../../api/mt5";
import type { Mt5Connection, Mt5Order, Mt5OrderRecord, Mt5Position, Mt5Symbol } from "../../api/mt5";
import { Mt5AccountPanel } from "./Mt5AccountPanel";
import { Mt5OrdersLog } from "./Mt5OrdersLog";
import { Mt5OrderTicket } from "./Mt5OrderTicket";
import { Mt5KillSwitch, Mt5RiskPanel } from "./Mt5RiskPanel";
import { RISK, orderRecord } from "./mt5TestData";
import { useMt5OrdersLog, type Live, type OrdersLog } from "./useMt5Orders";

vi.mock("../../api/mt5", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/mt5")>()),
  createMt5Order: vi.fn(), closeAllMt5: vi.fn(), putMt5Risk: vi.fn(), getMt5Symbol: vi.fn(), listMt5OrdersLog: vi.fn(), getMt5Risk: vi.fn(),
  getMt5Positions: vi.fn(), getMt5Orders: vi.fn(), getMt5Deals: vi.fn(),
}));

const eur: Mt5Symbol = {
  name: "EURUSD.m", base_name: "EURUSD", group: "Forex M", path: "Forex M\\EURUSD.m", description: "Euro vs US Dollar", digits: 5, point: "0.00001", contract_size: "100000",
  tick_size: "0.00001", tick_value: "1", volume_min: "0.01", volume_max: "100", volume_step: "0.01", currency_base: "EUR", currency_profit: "USD", currency_margin: "EUR",
  trade_mode: 4, calc_mode: 0, swap_mode: 1, swap_long: "-6.5", swap_short: "1.2", stops_level: 0, sessions: { mon: [], tue: [], wed: [], thu: [], fri: [], sat: [], sun: [] },
  active: true, updated_at: "2026-12-02T10:00:00+00:00",
};
const conn = (over: Partial<Mt5Connection> = {}): Mt5Connection => ({
  id: "c1", label: "demo", state: "online", last_seen_at: "", bridge_version: "0.3.0", is_demo: true,
  account: { login: "1", server: "S", currency: "USD", trade_mode: "demo", leverage: 500, balance: "10000.00", equity: "10000.00" },
  terminal: { build: 1, connected: true, trade_allowed: true, company: "x" }, quote: null, orders_allowed: true, orders_note: "Orders are carried out on this demo account.", created_at: "",
  orders_enabled: true, kill_switch: false, bridge_trading: { allowed: true, max_lots_per_order: "0.1000", max_open_positions: 5, done: 0, refused: 0, last: "" }, deals_total: 0, ...over,
});
const emptyLog = (items: Mt5OrderRecord[] | null = []): OrdersLog => ({ items, total: items?.length ?? 0, error: "", reload: vi.fn(async () => undefined), busy: false });
const position = (over: Partial<Mt5Position> = {}): Mt5Position => ({
  ticket: 41, symbol: "EURUSD.m", side: "buy", volume: "0.02", price_open: "1.08000", sl: "1.07500", tp: "0", price_current: "1.08100", swap: "0.00", profit: "10.00",
  time_msc: 1795850000000, magic: 20261203, comment: "AB:abc", ...over,
});
const pendingOrder = (over: Partial<Mt5Order> = {}): Mt5Order => ({
  ticket: 42, symbol: "EURUSD.m", type: "buy_limit", volume: "0.01", price: "1.07000", sl: "0", tp: "0", time_setup_msc: 1795850000000, expiration: 0, magic: 0, comment: "", ...over,
});
const live = (positions: Mt5Position[] | null, orders: Mt5Order[] | null): Live => ({ positions, orders, error: "", reload: vi.fn(async () => undefined) });

beforeEach(() => {
  vi.mocked(api.getMt5Symbol).mockResolvedValue(eur);
  vi.mocked(api.putMt5Risk).mockImplementation(async (_id, change) => ({ ...RISK, ...(change as object) }) as api.Mt5Risk);
});
afterEach(() => { cleanup(); vi.resetAllMocks(); vi.useRealTimers(); });

const ticket = (over: Partial<Parameters<typeof Mt5OrderTicket>[0]> = {}) => (
  <Mt5OrderTicket connection={conn()} symbol={eur} bid="1.08012" ask="1.08020" watched risk={RISK} log={emptyLog()} {...over} />
);
const fill = (label: string | RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const click = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));

describe("Order ticket", () => {
  it("is disabled, with the connection's reason in view, when the app will not queue an order", () => {
    render(ticket({ connection: conn({ orders_allowed: false, orders_note: "Orders are switched off on the server (MT5_ORDERS_ENABLED is not true)." }) }));
    fill("Lots", "0.01");
    fill("Stop loss (price)", "1.07900");
    const review = screen.getByRole("button", { name: "Review order" }) as HTMLButtonElement;
    expect(review.disabled).toBe(true);
    expect(review.title).toContain("MT5_ORDERS_ENABLED");
    expect(screen.getByRole("status").textContent).toContain("MT5_ORDERS_ENABLED");
    expect(screen.getAllByText("DEMO").length).toBeGreaterThan(0);
    click("Review order");
    expect(screen.queryByRole("group", { name: "Confirm the order" })).toBeNull();
    expect(api.createMt5Order).not.toHaveBeenCalled();
  });

  it("explains why it cannot be sent, one reason at a time, and enables itself when it can", () => {
    render(ticket());
    const review = () => screen.getByRole("button", { name: "Review order" }) as HTMLButtonElement;
    expect(review().disabled).toBe(true);
    expect(screen.getByRole("status").textContent).toContain("Enter the lots");
    fill("Lots", "0.5");
    expect(screen.getByRole("status").textContent).toContain("Over your limit of 0.1 lots");
    fill("Lots", "0.01");
    expect(screen.getByRole("status").textContent).toContain("A stop loss is required");
    fill("Stop loss (price)", "1.08500");
    expect(screen.getByRole("status").textContent).toContain("The stop loss must be below");
    fill("Stop loss (price)", "1.07900");
    expect(review().disabled).toBe(false);
    expect(screen.queryByText(/Cannot send yet/)).toBeNull();
  });

  it("shows only what the order type needs: price for limit and stop, take profit and stop entry collapsed", () => {
    const { container } = render(ticket());
    expect(screen.queryByLabelText("Price")).toBeNull(); // market order
    expect(screen.getByLabelText("Stop loss (price)")).toBeTruthy(); // the stop always shows
    const more = container.querySelector("details.ui-more") as HTMLDetailsElement;
    expect(more.open).toBe(false);
    fill("Order type", "limit");
    expect(screen.getByLabelText("Price")).toBeTruthy();
    fill("Take profit (price)", "1.08300");
    expect(more.open).toBe(true); // stays open while it holds a value
    expect(more.querySelector("summary")?.textContent).toBe("Take profit 1.08300");
  });

  it("shows no live price when there is none, and offers to watch the symbol", () => {
    const onWatch = vi.fn();
    render(ticket({ bid: null, ask: null, watched: false, onWatch }));
    fill("Lots", "0.01");
    fill("Stop loss (price)", "1.07900");
    expect(screen.getByRole("status").textContent).toContain("No live price");
    click("Watch for a live price");
    expect(onWatch).toHaveBeenCalledOnce();
  });

  it("shows value per point, loss at the stop, profit at the target and margin, then sends exact strings", async () => {
    vi.mocked(api.createMt5Order).mockResolvedValue(orderRecord());
    const onPlaced = vi.fn();
    render(ticket({ onPlaced }));
    fill("Lots", "0.01");
    fill("Stop loss (price)", "1.07900");
    fill("Take profit (price)", "1.08300");
    const worth = within(screen.getByLabelText("What this order is worth"));
    expect(worth.getByText("0.01 USD")).toBeTruthy(); // value per point
    expect(worth.getByText("1.20 USD")).toBeTruthy(); // loss at the stop: 120 points x 0.01
    expect(worth.getByText("2.80 USD")).toBeTruthy(); // profit at the target: 280 points x 0.01

    click("Review order");
    const confirm = within(screen.getByRole("group", { name: "Confirm the order" }));
    expect(confirm.getByText(/BUY 0.01 lots EURUSD.m/)).toBeTruthy();
    expect(confirm.getByText("1.07900 (120 points)")).toBeTruthy();
    expect(confirm.getByText("1.08300 (280 points)")).toBeTruthy();
    expect(confirm.getByText("1.20 USD")).toBeTruthy();
    expect(confirm.getByText("2.80 USD")).toBeTruthy();
    expect(confirm.getByText("2.16 USD")).toBeTruthy(); // margin: 0.01 x 100000 x 1.0802 / 500
    expect(screen.getByText(/Estimated at 1:500/)).toBeTruthy();
    expect(screen.getByText("demo", { selector: "strong" })).toBeTruthy();
    expect(api.createMt5Order).not.toHaveBeenCalled(); // nothing is sent before the confirm

    click("Send order (demo)");
    await waitFor(() => expect(api.createMt5Order).toHaveBeenCalledOnce());
    expect(api.createMt5Order).toHaveBeenCalledWith("c1", { action: "market", symbol: "EURUSD.m", side: "buy", volume: "0.01", sl: "1.07900", tp: "1.08300" });
    expect(screen.getByText(/Queued: waiting for the bridge/)).toBeTruthy();
    expect(onPlaced).toHaveBeenCalledOnce();
  });

  it("takes a stop by distance and sends the price it comes to", async () => {
    vi.mocked(api.createMt5Order).mockResolvedValue(orderRecord());
    render(ticket());
    fill("Lots", "0.02");
    const slSwitch = within(screen.getByRole("group", { name: "Stop loss entered as" }));
    fireEvent.click(slSwitch.getByRole("button", { name: "By distance" }));
    fill(/Stop loss \(points away\)/, "120");
    click("Review order");
    click("Send order (demo)");
    await waitFor(() => expect(api.createMt5Order).toHaveBeenCalled());
    expect(vi.mocked(api.createMt5Order).mock.calls[0][1]).toMatchObject({ volume: "0.02", sl: "1.07900" }); // 1.08020 - 120 points
  });

  it("sells at the bid and places a limit order at the price typed", async () => {
    vi.mocked(api.createMt5Order).mockResolvedValue(orderRecord({ action: "limit", side: "sell" }));
    render(ticket());
    click("Sell");
    fireEvent.change(screen.getByLabelText("Order type"), { target: { value: "limit" } });
    fill("Lots", "0.01");
    fill("Price", "1.09000");
    fill("Stop loss (price)", "1.09500");
    click("Review order");
    expect(screen.getByText(/limit at 1.09000/)).toBeTruthy();
    click("Send order (demo)");
    await waitFor(() => expect(api.createMt5Order).toHaveBeenCalled());
    expect(vi.mocked(api.createMt5Order).mock.calls[0][1]).toEqual({ action: "limit", symbol: "EURUSD.m", side: "sell", volume: "0.01", price: "1.09000", sl: "1.09500" });
  });

  it("shows the server's refusal with the check that failed", async () => {
    const refused = orderRecord({
      status: "rejected", reason: "max_lots_per_order: 0.11 lots is over the limit of 0.1 per order", took_ms: 12,
      checks: [{ name: "server_switch", ok: true, detail: "orders are switched on at the server" }, { name: "max_lots_per_order", ok: false, detail: "0.11 lots is over the limit of 0.1 per order" }],
    });
    vi.mocked(api.createMt5Order).mockResolvedValue(refused);
    render(ticket());
    fill("Lots", "0.01");
    fill("Stop loss (price)", "1.07900");
    click("Review order");
    click("Send order (demo)");
    expect(await screen.findByText(/Rejected/)).toBeTruthy();
    expect(screen.getByText("max_lots_per_order: 0.11 lots is over the limit of 0.1 per order")).toBeTruthy();
    expect(screen.getByText("12 ms from the click to the result.")).toBeTruthy();
  });

  it("shows a failed request as an error and stays on the confirm step", async () => {
    vi.mocked(api.createMt5Order).mockRejectedValue(new Error("network down"));
    render(ticket());
    fill("Lots", "0.01");
    fill("Stop loss (price)", "1.07900");
    click("Review order");
    click("Send order (demo)");
    expect(await screen.findByText(/network down|went wrong|problem/i)).toBeTruthy();
    expect(screen.getByRole("group", { name: "Confirm the order" })).toBeTruthy();
  });

  it("updates the order's status from the log without a reload", async () => {
    vi.mocked(api.createMt5Order).mockResolvedValue(orderRecord());
    const view = render(ticket());
    fill("Lots", "0.01");
    fill("Stop loss (price)", "1.07900");
    click("Review order");
    click("Send order (demo)");
    await screen.findByText(/Queued: waiting for the bridge/);
    const done = orderRecord({
      status: "done", took_ms: 180, finished_at: "2026-12-02T19:30:00.180+00:00",
      result: { retcode: 10009, message: "Request executed", order_ticket: 5, deal_ticket: 6, price: "1.08020", volume: "0.01", bridge_time_msc: 1 },
    });
    view.rerender(ticket({ log: emptyLog([done]) }));
    expect(await screen.findByText(/^Done$/)).toBeTruthy();
    expect(screen.getByText("Request executed. Filled 0.01 at 1.08020")).toBeTruthy();
    expect(screen.getByText("180 ms from the click to the result.")).toBeTruthy();
    expect(screen.queryByText(/Queued/)).toBeNull();
  });
});

describe("Orders log", () => {
  const rows = [
    orderRecord({ id: "a", status: "done", took_ms: 150, result: { retcode: 10009, message: "Request executed", order_ticket: 5, deal_ticket: 6, price: "1.08020", volume: "0.01", bridge_time_msc: 1 } }),
    orderRecord({ id: "b", status: "rejected", comment: "AB:bbbb", reason: "kill_switch: the kill switch is on", action: "limit", price: "1.07",
      checks: [{ name: "server_switch", ok: true, detail: "orders are switched on at the server" }, { name: "kill_switch", ok: false, detail: "the kill switch is on" }] }),
    orderRecord({ id: "c", status: "rejected", comment: "AB:cccc", result: { retcode: 10019, message: "No money", order_ticket: null, deal_ticket: null, price: null, volume: null, bridge_time_msc: null } }),
    orderRecord({ id: "d", status: "unknown", comment: "AB:dddd", reason: "no result within 10 seconds" }),
  ];

  it("lists each order with its status, the broker's message and the checks that ran", () => {
    render(<Mt5OrdersLog log={emptyLog(rows)} />);
    const table = within(screen.getByRole("table", { name: "Orders" }));
    expect(table.getAllByRole("row")).toHaveLength(5); // header + 4
    expect(table.getByText(/Request executed. Filled 0.01 at 1.08020 · 150 ms/)).toBeTruthy();
    expect(table.getByText("Broker: No money (10019)")).toBeTruthy();
    expect(table.getAllByText(/kill_switch: the kill switch is on/).length).toBeGreaterThan(0);
    const checks = within(screen.getByRole("list", { name: "Checks for order AB:bbbb" }));
    expect(checks.getByText(/passed/)).toBeTruthy();
    expect(checks.getByText(/FAILED/).parentElement?.textContent).toContain("kill_switch: the kill switch is on");
    expect(table.getAllByText("rejected")).toHaveLength(2);
    expect(table.getByText("unknown")).toBeTruthy();
  });

  it("filters by status and has an empty state", () => {
    render(<Mt5OrdersLog log={emptyLog(rows)} />);
    fireEvent.change(screen.getByLabelText("Status"), { target: { value: "done" } });
    expect(within(screen.getByRole("table", { name: "Orders" })).getAllByRole("row")).toHaveLength(2);
    cleanup();
    render(<Mt5OrdersLog log={emptyLog([])} />);
    expect(screen.getByText(/No orders yet/)).toBeTruthy();
  });

  it("shows times in IST with the UTC time on hover", () => {
    render(<Mt5OrdersLog log={emptyLog([rows[0]])} />);
    const time = screen.getByText(/Dec 2026/, { selector: "time" });
    expect(time.textContent).toContain("01:00"); // 19:30 UTC is 01:00 IST the next day
    expect(time.getAttribute("title")).toContain("19:30");
  });
});

describe("Kill switch", () => {
  it("turns on with one click and says what still works", async () => {
    const changed = vi.fn();
    render(<Mt5KillSwitch connection={conn()} onChanged={changed} />);
    click("Kill switch");
    await waitFor(() => expect(api.putMt5Risk).toHaveBeenCalledWith("c1", { kill_switch: true }));
    expect(changed).toHaveBeenCalled();
  });

  it("is always visible as ON, and turning it off asks first", async () => {
    render(<Mt5KillSwitch connection={conn({ kill_switch: true, orders_allowed: false })} onChanged={() => undefined} />);
    expect(screen.getByText(/New orders are refused/)).toBeTruthy();
    const on = screen.getByRole("button", { name: "KILL SWITCH ON" });
    expect(on.getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(on);
    expect(api.putMt5Risk).not.toHaveBeenCalled();
    fireEvent.click(await screen.findByRole("button", { name: "Turn off" }));
    await waitFor(() => expect(api.putMt5Risk).toHaveBeenCalledWith("c1", { kill_switch: false }));
  });

  it("shows the server's error when it cannot be changed", async () => {
    vi.mocked(api.putMt5Risk).mockRejectedValue(new Error("boom"));
    render(<Mt5KillSwitch connection={conn()} onChanged={() => undefined} />);
    click("Kill switch");
    expect((await screen.findByRole("alert")).textContent).toBeTruthy();
  });
});

describe("Risk settings", () => {
  it("saves strings and goes back to defaults for a blank loss limit and symbol list", async () => {
    const save = vi.fn<(change: api.Mt5RiskChange) => Promise<api.Mt5Risk>>(async () => RISK);
    render(<Mt5RiskPanel connection={conn()} risk={RISK} error="" save={save} />);
    fill("Largest lots per order", "0.05");
    fill("Largest open positions and orders", "2");
    fill("Daily loss limit (USD)", "150.50");
    fill("Allowed symbols", "EURUSD.m, XAUUSD.m");
    click("Save risk settings");
    await waitFor(() => expect(save).toHaveBeenCalled());
    expect(save).toHaveBeenCalledWith({
      max_lots_per_order: "0.05", max_open_positions: 2, max_total_lots: "0.3", daily_loss_limit: "150.50", require_stop: true, allowed_symbols: ["EURUSD.m", "XAUUSD.m"],
    });
    fill("Daily loss limit (USD)", "");
    fill("Allowed symbols", "");
    click("Save risk settings");
    await waitFor(() => expect(save).toHaveBeenCalledTimes(2));
    expect(save.mock.calls[1][0]).toMatchObject({ daily_loss_limit: null, allowed_symbols: null });
  });

  it("refuses a bad position count without asking the server, and shows the day's loss", () => {
    const save = vi.fn<(change: api.Mt5RiskChange) => Promise<api.Mt5Risk>>(async () => RISK);
    render(<Mt5RiskPanel connection={conn()} risk={{ ...RISK, loss_today: "42.00" }} error="" save={save} />);
    fill("Largest open positions and orders", "0");
    click("Save risk settings");
    expect(save).not.toHaveBeenCalled();
    expect(screen.getByText(/whole number of at least 1/)).toBeTruthy();
    expect(within(screen.getByLabelText("Today")).getByText("42.00 USD")).toBeTruthy();
    expect(screen.getByText(/hard limits of its own \(0.1000 lots per order, 5 open\)/)).toBeTruthy();
  });
});

describe("Account actions", () => {
  const panel = (c: Mt5Connection, positions: Mt5Position[] | null = [position()], orders: Mt5Order[] | null = [pendingOrder()], log?: OrdersLog) => (
    <Mt5AccountPanel connection={c} live={live(positions, orders)} log={log} />
  );

  it("part-closes a position after a confirm, with the lots as a string", async () => {
    vi.mocked(api.createMt5Order).mockResolvedValue(orderRecord({ action: "close_position", side: "sell", position_ticket: 41, volume: "0.01" }));
    render(panel(conn()));
    click("Close position 41");
    await waitFor(() => expect(api.getMt5Symbol).toHaveBeenCalled());
    fill("Lots to close", "0.01");
    expect(screen.getByText("A part close: the rest stays open.")).toBeTruthy();
    await waitFor(() => expect((screen.getByRole("button", { name: "Part close" }) as HTMLButtonElement).disabled).toBe(false));
    click("Part close");
    expect(api.createMt5Order).not.toHaveBeenCalled();
    expect(screen.getByText(/0.01 of 0.02 lots of EURUSD.m/)).toBeTruthy();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(api.createMt5Order).toHaveBeenCalledWith("c1", { action: "close_position", position_ticket: 41, volume: "0.01" }));
    expect(await screen.findByText(/Queued: waiting for the bridge/)).toBeTruthy();
  });

  it("refuses a close that does not fit the step or the position", async () => {
    render(panel(conn()));
    click("Close position 41");
    await waitFor(() => expect(api.getMt5Symbol).toHaveBeenCalled());
    fill("Lots to close", "0.015");
    expect(await screen.findByText(/steps of 0.01/)).toBeTruthy();
    expect((screen.getByRole("button", { name: "Part close" }) as HTMLButtonElement).disabled).toBe(true);
    fill("Lots to close", "0.05");
    expect(screen.getByText("The position is only 0.02 lots.")).toBeTruthy();
    fill("Lots to close", "0.02");
    expect((screen.getByRole("button", { name: "Close position" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("changes the stops of a position, sending only what changed", async () => {
    vi.mocked(api.createMt5Order).mockResolvedValue(orderRecord({ action: "modify_position", position_ticket: 41 }));
    render(panel(conn()));
    click("Change stops of position 41");
    expect(screen.getByRole("status").textContent).toContain("Nothing has changed.");
    fill("Stop loss (price)", "1.07600");
    fill("Take profit (price)", "1.09000");
    click("Apply");
    await waitFor(() => expect(api.createMt5Order).toHaveBeenCalled());
    expect(api.createMt5Order).toHaveBeenCalledWith("c1", { action: "modify_position", position_ticket: 41, sl: "1.07600", tp: "1.09000" });
  });

  it("removes a stop by clearing it, as a stop of 0", async () => {
    vi.mocked(api.createMt5Order).mockResolvedValue(orderRecord());
    render(panel(conn()));
    click("Change stops of position 41");
    fill("Stop loss (price)", "");
    click("Apply");
    await waitFor(() => expect(api.createMt5Order).toHaveBeenCalled());
    expect(api.createMt5Order).toHaveBeenCalledWith("c1", { action: "modify_position", position_ticket: 41, sl: "0" });
  });

  it("changes and cancels a pending order", async () => {
    vi.mocked(api.createMt5Order).mockResolvedValue(orderRecord({ action: "cancel_order", side: null, order_ticket: 42 }));
    render(panel(conn()));
    fireEvent.click(screen.getByRole("tab", { name: /Pending orders/ }));
    click("Change pending order 42");
    fill("Order price", "1.07200");
    click("Apply");
    await waitFor(() => expect(api.createMt5Order).toHaveBeenCalledWith("c1", { action: "modify_order", order_ticket: 42, price: "1.07200" }));
    click("Cancel pending order 42");
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cancel the order" }));
    await waitFor(() => expect(api.createMt5Order).toHaveBeenLastCalledWith("c1", { action: "cancel_order", order_ticket: 42 }));
  });

  it("closes all positions only after a confirm", async () => {
    vi.mocked(api.closeAllMt5).mockResolvedValue({ items: [orderRecord({ action: "close_position", side: "sell", position_ticket: 41 })] });
    render(panel(conn()));
    click("Close all positions");
    expect(screen.getByText(/One close order is made for every open position/)).toBeTruthy();
    expect(api.closeAllMt5).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Close all" }));
    await waitFor(() => expect(api.closeAllMt5).toHaveBeenCalledWith("c1"));
    expect(await screen.findByText(/Queued: waiting for the bridge/)).toBeTruthy();
  });

  it("shows an action's status from the log as it changes", async () => {
    vi.mocked(api.createMt5Order).mockResolvedValue(orderRecord({ id: "z", action: "close_position", side: "sell", position_ticket: 41 }));
    const view = render(panel(conn()));
    click("Close position 41");
    await waitFor(() => expect(api.getMt5Symbol).toHaveBeenCalled());
    fill("Lots to close", "0.02");
    await waitFor(() => expect((screen.getByRole("button", { name: "Close position" }) as HTMLButtonElement).disabled).toBe(false));
    click("Close position");
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Close" }));
    await screen.findByText(/Queued: waiting for the bridge/);
    view.rerender(panel(conn(), [position()], [], emptyLog([orderRecord({ id: "z", action: "close_position", side: "sell", position_ticket: 41, status: "done", took_ms: 90, result: { retcode: 10009, message: "Request executed", order_ticket: 1, deal_ticket: 2, price: "1.08012", volume: "0.02", bridge_time_msc: 1 } })])));
    expect(await screen.findByText(/^Done$/)).toBeTruthy();
  });

  it("disables every action with the reason when orders are off, but keeps closing under the kill switch", () => {
    const off = conn({ orders_allowed: false, orders_note: "Orders are switched off on the server (MT5_ORDERS_ENABLED is not true)." });
    const view = render(panel(off));
    const close = screen.getByRole("button", { name: "Close position 41" }) as HTMLButtonElement;
    expect(close.disabled).toBe(true);
    expect(close.title).toContain("MT5_ORDERS_ENABLED");
    expect((screen.getByRole("button", { name: "Close all positions" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/Actions are off: Orders are switched off/)).toBeTruthy();
    view.unmount();
    render(panel(conn({ orders_allowed: false, kill_switch: true, orders_note: "The kill switch is on." })));
    expect((screen.getByRole("button", { name: "Close position 41" }) as HTMLButtonElement).disabled).toBe(false);
    expect((screen.getByRole("button", { name: "Close all positions" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("has empty states and no actions to offer when nothing is open", () => {
    render(panel(conn(), [], []));
    expect(screen.getByText("No open positions on this account.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Close all/ })).toBeNull();
  });
});

describe("Order status polling", () => {
  it("reads the log every second and shows a status change without a reload", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "setTimeout", "clearTimeout"] });
    const sent = orderRecord({ status: "sent" });
    const done = orderRecord({ status: "done", took_ms: 200 });
    vi.mocked(api.listMt5OrdersLog).mockResolvedValue({ items: [sent], total: 1 });
    const { result } = renderHook(() => useMt5OrdersLog("c1"));
    await act(async () => { await vi.advanceTimersByTimeAsync(10); });
    expect(result.current.items?.[0].status).toBe("sent");
    expect(result.current.busy).toBe(true);
    vi.mocked(api.listMt5OrdersLog).mockResolvedValue({ items: [done], total: 1 });
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    expect(result.current.items?.[0].status).toBe("done");
    expect(result.current.busy).toBe(false);
    const calls = vi.mocked(api.listMt5OrdersLog).mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    expect(vi.mocked(api.listMt5OrdersLog).mock.calls.length - calls).toBeGreaterThanOrEqual(2);
  });

  it("keeps its one-second beat when the screen re-renders more often than that", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "setTimeout", "clearTimeout"] });
    vi.mocked(api.listMt5OrdersLog).mockResolvedValue({ items: [], total: 0 });
    const { rerender } = renderHook(() => useMt5OrdersLog("c1"));
    await act(async () => { await vi.advanceTimersByTimeAsync(10); });
    const before = vi.mocked(api.listMt5OrdersLog).mock.calls.length;
    for (let i = 0; i < 10; i += 1) {
      await act(async () => { await vi.advanceTimersByTimeAsync(400); });
      rerender(); // a quote arrives, the parent renders again
    }
    expect(vi.mocked(api.listMt5OrdersLog).mock.calls.length - before).toBeGreaterThanOrEqual(3); // 4 seconds passed
  });

  it("does not read while the browser tab is hidden", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "setTimeout", "clearTimeout"] });
    vi.mocked(api.listMt5OrdersLog).mockResolvedValue({ items: [], total: 0 });
    renderHook(() => useMt5OrdersLog("c1"));
    await act(async () => { await vi.advanceTimersByTimeAsync(10); });
    const before = vi.mocked(api.listMt5OrdersLog).mock.calls.length;
    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "hidden" });
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(vi.mocked(api.listMt5OrdersLog).mock.calls.length).toBe(before);
    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "visible" });
  });
});
