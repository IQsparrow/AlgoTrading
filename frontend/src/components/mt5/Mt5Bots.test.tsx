/** @vitest-environment jsdom */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../../api/mt5";
import { ApiError } from "../../api/client";
import * as strategies from "../../api/strategies";
import type { Mt5BotResults, Mt5Connection, Mt5Decision, Mt5Deployment, Mt5DeploymentDetail } from "../../api/mt5";
import type { StrategyDsl } from "../../api/types";
import type { Bar } from "../../lib/candles";
import { bodyFromForm, botMarkers, EMPTY_FORM, moneyTone, secondsLeft, shortValue, signedMoney } from "../../lib/mt5Bots";
import { orderRecord } from "./mt5TestData";
import { Mt5BotForm } from "./Mt5BotForm";
import { Mt5BotPage } from "./Mt5BotPage";
import { Mt5BotsScreen } from "./Mt5BotsScreen";
import { Mt5StudioTarget } from "./Mt5StudioTarget";

vi.mock("../../api/mt5", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/mt5")>()),
  listMt5Connections: vi.fn(), listMt5Deployments: vi.fn(), previewMt5Deployment: vi.fn(), createMt5Deployment: vi.fn(), getMt5Deployment: vi.fn(),
  startMt5Deployment: vi.fn(), pauseMt5Deployment: vi.fn(), stopMt5Deployment: vi.fn(), deleteMt5Deployment: vi.fn(), listMt5Decisions: vi.fn(),
  listMt5DeploymentOrders: vi.fn(), getMt5DeploymentResults: vi.fn(), listMt5Approvals: vi.fn(), approveMt5Order: vi.fn(), rejectMt5Order: vi.fn(),
  listMt5Signals: vi.fn(), getMt5Watch: vi.fn(), putMt5Risk: vi.fn(), listMt5Symbols: vi.fn(), getMt5Indicator: vi.fn(),
}));
vi.mock("../../api/strategies", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/strategies")>()),
  listStrategies: vi.fn(), listVersions: vi.fn(),
}));

const conn = (over: Partial<Mt5Connection> = {}): Mt5Connection => ({
  id: "c1", label: "demo", state: "online", last_seen_at: "", bridge_version: "0.4.0", is_demo: true,
  account: { login: "1", server: "S", currency: "USD", trade_mode: "demo", leverage: 500, balance: "10000.00", equity: "10000.00", margin_mode: "hedging" },
  terminal: { build: 1, connected: true, trade_allowed: true, company: "x" }, quote: null, orders_allowed: true, orders_note: "", created_at: "",
  orders_enabled: true, bots_enabled: true, kill_switch: false, deals_total: 0, ...over,
});

const bot = (over: Partial<Mt5Deployment> = {}): Mt5Deployment => ({
  id: "d1aaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", connection_id: "c1", label: "EMA cross", strategy_id: "s1", strategy_name: "EMA 9/21", strategy_version_id: "v1", strategy_version: 2, signal_model: null,
  symbol: "EURUSD.m", timeframe: "M1", sizing: { method: "fixed_lots", value: "0.01" }, mode: "auto", signal_source: "rules",
  limits: { max_open_positions: 1, max_trades_per_day: null, daily_loss_limit: null }, on_stop: "keep", status: "running", status_note: "", bars_needed: 100,
  last_bar_at: null, gap: null, open_positions: [], pending_entries: 0, today: "0.00", started_at: null, stopped_at: null, created_at: "2026-12-04T10:00:00+00:00", ...over,
});

const decision = (over: Partial<Mt5Decision> = {}): Mt5Decision => ({
  id: "x1", bar_time: "2026-12-04T10:05:00+00:00", received_at: "2026-12-04T10:06:01+00:00", outcome: "enter_long", reason: "order queued: 0.01 lots buy",
  values: { close: "1.08040", ema_fast: "1.08031", ema_slow: "1.08012", rules: { long_entry: true, short_entry: false, long_exit: false, short_exit: false } },
  order_id: "o1aaaaaaaaaaaa", approval_id: null, ...over,
});

const results = (over: Partial<Mt5BotResults> = {}): Mt5BotResults => ({
  currency: "USD", trades: 3, open_trades: 1, wins: 2, losses: 1, win_rate: "66.7", profit: "4.20", gross_profit: "9.00", gross_loss: "-4.80", largest_loss: "-4.80",
  swap: "-0.10", commission: "-2.10", today_closed: "4.20", today_floating: "0.50", today: "4.70", items: [{
    position_id: 9001, side: "buy", volume: "0.01", opened_at: "2026-12-04T10:00:00+00:00", closed_at: "2026-12-04T10:30:00+00:00", open_price: "1.08000", close_price: "1.08100",
    profit: "1.00", swap: "0.00", commission: "-0.14", net: "0.86", order_id: "o1",
  }], ...over,
});

const bar = (time: number): Bar => ({ time: time as Bar["time"], open: 1, high: 1, low: 1, close: 1, volume: 0 });
const iso = (sec: number) => new Date(sec * 1000).toISOString();

beforeEach(() => {
  vi.mocked(api.listMt5Connections).mockResolvedValue({ items: [conn()] });
  vi.mocked(api.listMt5Deployments).mockResolvedValue({ items: [], bots_enabled: true });
  vi.mocked(api.listMt5Approvals).mockResolvedValue({ items: [] });
  vi.mocked(api.putMt5Risk).mockResolvedValue({} as api.Mt5Risk);
  vi.mocked(api.getMt5Watch).mockResolvedValue({ symbols: ["EURUSD.m", "XAUUSD.m"], max: 30 } as api.Mt5Watch);
  vi.mocked(strategies.listStrategies).mockResolvedValue([{ id: "s1", name: "EMA 9/21", description: "", created_at: "" }]);
  vi.mocked(strategies.listVersions).mockResolvedValue([{ id: "v1", strategy_id: "s1", version_int: 2, dsl_schema_version: "1.0", validated: true, created_at: "", dsl_json: {} as StrategyDsl }]);
});
afterEach(() => { cleanup(); vi.resetAllMocks(); vi.useRealTimers(); window.localStorage.clear(); });

describe("bot helpers", () => {
  it("counts down an approval and never goes below zero", () => {
    const start = Date.parse("2026-12-04T10:00:00Z");
    expect(secondsLeft("2026-12-04T10:01:00Z", start)).toBe(60);
    expect(secondsLeft("2026-12-04T10:01:00Z", start + 59_500)).toBe(1);
    expect(secondsLeft("2026-12-04T10:01:00Z", start + 61_000)).toBe(0);
    expect(secondsLeft("garbage", start)).toBe(0);
  });

  it("shows money with a plus for a gain, and tones it, without a float", () => {
    expect(signedMoney("4.20", "USD")).toBe("+4.20 USD");
    expect(signedMoney("-1.40", "USD")).toBe("-1.40 USD");
    expect(signedMoney("0.00", "USD")).toBe("0.00 USD");
    expect(moneyTone("-0.01")).toBe("down");
    expect(moneyTone("0.00")).toBe("neutral");
    expect(moneyTone("12345678901234567890.12")).toBe("up");
  });

  it("shortens a long stored value for display only, by rounding", () => {
    expect(shortValue("68.36413283746340219780526444")).toBe("68.364133");
    expect(shortValue("1.08031")).toBe("1.08031");
    expect(shortValue("-0.00000049999")).toBe("0.000000");
    expect(shortValue("n/a")).toBe("n/a");
  });

  it("builds the request from the form with amounts as text, and names the first problem", () => {
    const ok = bodyFromForm({ ...EMPTY_FORM, versionId: "v1", symbol: "EURUSD.m", sizingValue: "0.010", lossLimit: "50.5", maxTrades: "4" });
    expect(ok).toEqual({ body: expect.objectContaining({ sizing: { method: "fixed_lots", value: "0.010" }, daily_loss_limit: "50.5", max_trades_per_day: 4, max_open_positions: 1 }) });
    expect(ok).toEqual({ body: expect.objectContaining({ signal_source: "rules" }) }); // the strategy's own rules unless chosen otherwise
    expect(bodyFromForm({ ...EMPTY_FORM, versionId: "v1", symbol: "XAUUSD.m", signalSource: "external" })).toEqual({ body: expect.objectContaining({ signal_source: "external" }) });
    expect(bodyFromForm({ ...EMPTY_FORM, symbol: "EURUSD.m" })).toEqual({ error: "Choose a strategy version." });
    expect(bodyFromForm({ ...EMPTY_FORM, versionId: "v1" })).toEqual({ error: "Choose a symbol." });
    expect(bodyFromForm({ ...EMPTY_FORM, versionId: "v1", symbol: "X", sizingValue: "0" })).toEqual({ error: "Lots must be a number above zero." });
    expect(bodyFromForm({ ...EMPTY_FORM, versionId: "v1", symbol: "X", sizingMethod: "risk_percent", sizingValue: "-1" })).toEqual({ error: "Risk percent must be a number above zero." });
    expect(bodyFromForm({ ...EMPTY_FORM, versionId: "v1", symbol: "X", maxOpen: "11" })).toEqual({ error: "Open positions must be a whole number from 1 to 10." });
    expect(bodyFromForm({ ...EMPTY_FORM, versionId: "v1", symbol: "X", lossLimit: "abc" })).toEqual({ error: "The daily loss limit must be an amount above zero, or empty for none." });
  });

  it("marks only the bot's carried-out entries and exits, on bars that are loaded", () => {
    const bars = [bar(1000), bar(1060), bar(1120)];
    const entry = orderRecord({ id: "e", source: "bot:d1", status: "done", side: "buy", finished_at: iso(1070) });
    const exit = orderRecord({ id: "x", source: "bot:d1", action: "close_position", status: "done", side: "sell", finished_at: iso(1125) });
    const manual = orderRecord({ id: "m", source: "manual", status: "done", side: "buy", finished_at: iso(1070) });
    const queued = orderRecord({ id: "q", source: "bot:d1", status: "queued", side: "buy", finished_at: null });
    const other = orderRecord({ id: "o", source: "bot:d1", symbol: "XAUUSD.m", status: "done", side: "buy", finished_at: iso(1070) });
    const marks = botMarkers([entry, exit, manual, queued, other], "EURUSD.m", bars);
    expect(marks.map((m) => [m.time, m.text, m.shape])).toEqual([[1060, "BOT BUY", "arrowUp"], [1120, "BOT EXIT", "arrowDown"]]);
    // A replay that has not reached the exit shows only the entry.
    expect(botMarkers([entry, exit], "EURUSD.m", bars.slice(0, 2)).map((m) => m.text)).toEqual(["BOT BUY"]);
    expect(botMarkers([entry], "EURUSD.m", [])).toEqual([]);
  });
});

describe("Bots screen", () => {
  it("lists each bot with status, symbol, timeframe, mode, open position and today's result", async () => {
    vi.mocked(api.listMt5Deployments).mockResolvedValue({
      bots_enabled: true,
      items: [
        bot({ open_positions: [{ ticket: 5, side: "buy", volume: "0.01", price_open: "1.08", sl: "1.07", tp: "1.09", profit: "1.20" }], today: "-1.40" }),
        bot({ id: "d2", label: "RSI rule", symbol: "XAUUSD.m", timeframe: "M5", mode: "approval", status: "paused", today: "3.00", signal_source: "external" }),
      ],
    });
    render(<Mt5BotsScreen userId="u1" />);
    await screen.findByText("EMA cross");
    const rows = within(screen.getByRole("region", { name: "Bots" })).getAllByRole("row");
    expect(within(rows[1]).getByText("EMA cross")).toBeTruthy();
    expect(rows[1].textContent).toContain("EURUSD.m");
    expect(rows[1].textContent).toContain("M1");
    expect(rows[1].textContent).toContain("Auto");
    expect(rows[1].textContent).toContain("Running");
    expect(rows[1].textContent).toContain("buy 0.01");
    expect(rows[1].textContent).toContain("-1.40");
    expect(rows[1].textContent).not.toContain("Signals");
    expect(rows[2].textContent).toContain("Approval · Signals"); // a bot fed by outside signals says so
    expect(rows[2].textContent).toContain("Paused");
    expect(rows[2].textContent).toContain("+3.00");
    expect(screen.getAllByText("DEMO").length).toBeGreaterThan(0);
  });

  it("shows an empty state, and says when the server's bots switch is off", async () => {
    vi.mocked(api.listMt5Deployments).mockResolvedValue({ items: [], bots_enabled: false });
    render(<Mt5BotsScreen userId="u1" />);
    expect(await screen.findByText(/No bots yet/)).toBeTruthy();
    expect(screen.getByText(/MT5_BOTS_ENABLED is not true/)).toBeTruthy();
  });

  it("opens a bot's page from the list", async () => {
    vi.mocked(api.listMt5Deployments).mockResolvedValue({ items: [bot()], bots_enabled: true });
    vi.mocked(api.getMt5Deployment).mockResolvedValue({ ...bot(), events: [] });
    vi.mocked(api.listMt5Decisions).mockResolvedValue({ items: [], total: 0 });
    vi.mocked(api.listMt5DeploymentOrders).mockResolvedValue({ items: [], total: 0 });
    vi.mocked(api.getMt5DeploymentResults).mockResolvedValue(results());
    render(<Mt5BotsScreen userId="u1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Open bot EMA cross" }));
    expect(await screen.findByRole("button", { name: "Back to bots" })).toBeTruthy();
    expect(await screen.findByText(/No bar has closed since this bot started running/)).toBeTruthy();
  });
  it("shows why the list could not load in the table instead of grey placeholder rows that never fill", async () => {
    vi.mocked(api.listMt5Deployments).mockRejectedValue(new ApiError(404, "NOT_FOUND", "That item was not found."));
    render(<Mt5BotsScreen userId="u1" />);
    const table = await screen.findByRole("region", { name: "Bots" });
    await waitFor(() => expect(within(table).getByText("That item was not found.")).toBeTruthy());
    expect(within(table).queryByRole("status", { name: "Loading row" })).toBeNull();
  });

  it("never shows one connection's bots under another, and reads the new connection at once", async () => {
    let releaseFirst: (value: { items: Mt5Deployment[]; bots_enabled: boolean }) => void = () => undefined;
    vi.mocked(api.listMt5Connections).mockResolvedValue({ items: [conn(), conn({ id: "c2", label: "second" })] });
    vi.mocked(api.listMt5Deployments).mockImplementation((id: string) =>
      id === "c1"
        ? new Promise((resolve) => { releaseFirst = resolve; })
        : Promise.resolve({ bots_enabled: true, items: [bot({ id: "d9", connection_id: "c2", label: "Second bot" })] }));
    render(<Mt5BotsScreen userId="u1" />);
    await waitFor(() => expect(api.listMt5Deployments).toHaveBeenCalledWith("c1"));
    fireEvent.change(await screen.findByLabelText("Connection"), { target: { value: "c2" } });
    await waitFor(() => expect(api.listMt5Deployments).toHaveBeenCalledWith("c2"));
    await act(async () => releaseFirst({ bots_enabled: true, items: [bot({ label: "First bot" })] }));
    expect(await screen.findByText("Second bot")).toBeTruthy();
    expect(screen.queryByText("First bot")).toBeNull();
  });
});

describe("Create flow", () => {
  const fill = async () => {
    fireEvent.change(await screen.findByLabelText("Strategy"), { target: { value: "s1" } });
    await waitFor(() => expect(strategies.listVersions).toHaveBeenCalled());
    fireEvent.change(await screen.findByLabelText("Version"), { target: { value: "v1" } });
    fireEvent.change(await screen.findByLabelText("Symbol"), { target: { value: "EURUSD.m" } });
    fireEvent.click(screen.getByRole("button", { name: "Review" }));
  };

  it("splits the form into steps, keeps what was typed, and sums it up before Create", async () => {
    vi.mocked(api.previewMt5Deployment).mockResolvedValue({ ok: false, problem: "not yet" });
    render(<Mt5BotForm connection={conn()} onCreated={vi.fn()} onCancel={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "Create bot" })).toBeNull(); // not on the first step
    expect(screen.getByRole("button", { name: "Strategy and symbol" }).getAttribute("aria-current")).toBe("step");
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.change(screen.getByLabelText("Lots"), { target: { value: "0.05" } });
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect((screen.getByLabelText("Lots") as HTMLInputElement).value).toBe("0.05");
    fireEvent.click(screen.getByRole("button", { name: "Review" }));
    const summary = screen.getByRole("region", { name: "Review" });
    expect(summary.textContent).toContain("0.05 lots");
    expect(summary.textContent).toContain("Not chosen yet"); // no strategy or symbol yet
    expect((screen.getByRole("button", { name: "Create bot" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("shows the checks that will apply and the history needed, then creates the bot", async () => {
    vi.mocked(api.previewMt5Deployment).mockResolvedValue({
      ok: true, problem: null, bars_needed: 230, history_days: 4, late_window_seconds: 10, margin_mode: "hedging",
      checks: [{ name: "bots_switch", text: "MT5_BOTS_ENABLED is true on the server" }, { name: "kill_switch", text: "the kill switch is off" }],
      bot_checks: ["a bot manages only the positions it opened"],
    });
    vi.mocked(api.createMt5Deployment).mockResolvedValue(bot());
    const onCreated = vi.fn();
    render(<Mt5BotForm connection={conn()} onCreated={onCreated} onCancel={vi.fn()} />);
    await fill();
    expect(await screen.findByText(/Starting loads about/, {}, { timeout: 3000 })).toBeTruthy();
    expect(screen.getByText("230")).toBeTruthy();
    expect(screen.getByText(/arrives within 10 seconds of its close/)).toBeTruthy();
    expect(screen.getByText("bots_switch")).toBeTruthy();
    expect(screen.getByText(/a bot manages only the positions it opened/)).toBeTruthy();
    const body = vi.mocked(api.previewMt5Deployment).mock.calls[0][1];
    expect(body).toMatchObject({ strategy_version_id: "v1", symbol: "EURUSD.m", timeframe: "M5", mode: "approval", sizing: { method: "fixed_lots", value: "0.01" } });
    fireEvent.click(screen.getByRole("button", { name: "Create bot" }));
    await waitFor(() => expect(onCreated).toHaveBeenCalledWith(bot()));
    expect(vi.mocked(api.createMt5Deployment).mock.calls[0][0]).toBe("c1");
  });

  it("makes a bot that takes outside signals, and says the message never sets the stop or the size", async () => {
    vi.mocked(api.previewMt5Deployment).mockResolvedValue({
      ok: true, problem: null, bars_needed: 100, history_days: 4, late_window_seconds: 10, margin_mode: "hedging",
      checks: [{ name: "signals_switch", text: "MT5_SIGNALS_ENABLED is true on the server (outside-signal bots)" }],
      bot_checks: ["the stop loss, target and lots are this bot's own, never the message's"],
    });
    vi.mocked(api.createMt5Deployment).mockResolvedValue(bot({ signal_source: "external" }));
    render(<Mt5BotForm connection={conn()} onCreated={vi.fn()} onCancel={vi.fn()} />);
    const source = (await screen.findByLabelText("Entries come from")) as HTMLSelectElement;
    expect(source.value).toBe("rules");
    fireEvent.change(source, { target: { value: "external" } });
    expect(screen.getByText(/a message never sets them/)).toBeTruthy();
    await fill();
    expect(screen.getByRole("region", { name: "Review" }).textContent).toContain("Outside signals (Telegram)");
    expect(await screen.findByText("signals_switch", {}, { timeout: 3000 })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Create bot" }));
    await waitFor(() => expect(api.createMt5Deployment).toHaveBeenCalled());
    expect(vi.mocked(api.createMt5Deployment).mock.calls[0][1]).toMatchObject({ signal_source: "external", mode: "approval" });
  });

  it("shows the server's reason when a bot cannot be made, and keeps Create disabled", async () => {
    vi.mocked(api.previewMt5Deployment).mockResolvedValue({ ok: false, problem: "this strategy uses partial exits, which run in the Indian backtest only" });
    render(<Mt5BotForm connection={conn()} onCreated={vi.fn()} onCancel={vi.fn()} />);
    await fill();
    expect(await screen.findByText(/partial exits/, {}, { timeout: 3000 })).toBeTruthy();
    expect((screen.getByRole("button", { name: "Create bot" }) as HTMLButtonElement).disabled).toBe(true);
    expect(api.createMt5Deployment).not.toHaveBeenCalled();
  });

  it("only offers symbols on the watch list, and says when it is empty", async () => {
    vi.mocked(api.getMt5Watch).mockResolvedValue({ symbols: [], max: 30 } as api.Mt5Watch);
    render(<Mt5BotForm connection={conn()} onCreated={vi.fn()} onCancel={vi.fn()} />);
    expect(await screen.findByText(/watch list is empty/)).toBeTruthy();
  });
});

describe("Bot page", () => {
  const load = (over: Partial<Mt5DeploymentDetail> = {}, orders = [orderRecord({ source: "bot:d1", status: "done" })]) => {
    vi.mocked(api.getMt5Deployment).mockResolvedValue({ ...bot(), events: [{ at: "2026-12-04T10:00:00+00:00", kind: "started", text: "start requested; loading history", order_id: null }], ...over });
    vi.mocked(api.listMt5Decisions).mockResolvedValue({ items: [decision(), decision({ id: "x2", outcome: "late", reason: "late, no action: the bar arrived 12 s after its close", values: {}, order_id: null })], total: 2 });
    vi.mocked(api.listMt5DeploymentOrders).mockResolvedValue({ items: orders, total: orders.length });
    vi.mocked(api.getMt5DeploymentResults).mockResolvedValue(results());
  };
  const page = () => render(<Mt5BotPage connection={conn()} deploymentId="d1aaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" onBack={vi.fn()} onChanged={vi.fn()} />);

  it("shows a decision for each bar with the values behind it", async () => {
    load();
    page();
    const table = await screen.findByRole("region", { name: "Decisions, one for each closed bar" });
    const rows = within(table).getAllByRole("row");
    expect(rows[1].textContent).toContain("Enter long");
    expect(rows[1].textContent).toContain("close 1.08040");
    expect(rows[1].textContent).toContain("ema_fast 1.08031");
    expect(rows[1].textContent).toContain("rules true: long entry");
    expect(rows[2].textContent).toContain("Late, no action");
    expect(rows[2].textContent).toContain("arrived 12 s after its close");
  });

  it("shows the signals an outside-signal bot received and what became of each, and no Signals tab for a rules bot", async () => {
    load({ signal_source: "external" });
    vi.mocked(api.listMt5Signals).mockResolvedValue({ enabled: false, items: [
      { id: "g1", action: "ENTER_SHORT", source: "telegram", note: "Telegram chat -1001234567890 message 41", status: "taken", detail: "order queued: 0.01 lots sell", received_at: "2026-12-04T10:05:20+00:00", settled_at: "2026-12-04T10:06:01+00:00" },
      { id: "g2", action: "ENTER_LONG", source: "telegram", note: "", status: "expired", detail: "its bar had passed; nothing is acted on late", received_at: "2026-12-04T09:00:00+00:00", settled_at: "2026-12-04T10:06:01+00:00" },
    ] });
    const view = page();
    expect(await screen.findByText(/Entries come only from outside signals/)).toBeTruthy();
    expect(api.listMt5Signals).not.toHaveBeenCalled(); // read only once the tab is open
    fireEvent.click(screen.getByRole("tab", { name: "Signals" }));
    const table = await screen.findByRole("region", { name: "Outside signals this bot received" });
    const rows = within(table).getAllByRole("row");
    expect(rows[1].textContent).toContain("Enter short");
    expect(rows[1].textContent).toContain("Taken");
    expect(rows[2].textContent).toContain("Dropped");
    expect(rows[2].textContent).toContain("nothing is acted on late");
    expect(screen.getByText(/Outside signals are switched off on this server/)).toBeTruthy();
    view.unmount();

    load();
    page();
    await screen.findByRole("region", { name: "Decisions, one for each closed bar" });
    expect(screen.queryByRole("tab", { name: "Signals" })).toBeNull();
  });

  it("shows the bot's orders and its results from the deals", async () => {
    load();
    page();
    fireEvent.click(await screen.findByRole("tab", { name: "Orders" }));
    expect((await screen.findAllByText(/EURUSD.m/)).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("tab", { name: "Results" }));
    expect(await screen.findByText("66.7%")).toBeTruthy();
    expect(screen.getByText("+4.20 USD")).toBeTruthy();
    expect(screen.getByText("-4.80")).toBeTruthy();
    expect(screen.getByText("+0.86")).toBeTruthy();
  });

  it("starts, pauses and stops, and asks before stopping", async () => {
    load();
    vi.mocked(api.pauseMt5Deployment).mockResolvedValue(bot({ status: "paused" }));
    vi.mocked(api.stopMt5Deployment).mockResolvedValue({ deployment: bot({ status: "stopped" }), close_orders: [] });
    page();
    fireEvent.click(await screen.findByRole("button", { name: "Pause" }));
    await waitFor(() => expect(api.pauseMt5Deployment).toHaveBeenCalledWith("c1", "d1aaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"));
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog.textContent).toContain("positions stay open");
    expect(api.stopMt5Deployment).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: "Stop" }));
    await waitFor(() => expect(api.stopMt5Deployment).toHaveBeenCalled());
  });

  it("offers Start for a stopped bot and Resume for a paused one, and says what a stop will do", async () => {
    load({ status: "paused", on_stop: "close" });
    page();
    expect(await screen.findByRole("button", { name: "Resume" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect((await screen.findByRole("dialog")).textContent).toContain("a close order is sent for each");
  });

  it("shows a refused start in the page", async () => {
    load({ status: "stopped" });
    vi.mocked(api.startMt5Deployment).mockRejectedValue(new Error("bots are switched off at the server (MT5_BOTS_ENABLED)"));
    page();
    fireEvent.click(await screen.findByRole("button", { name: "Start" }));
    expect(await screen.findByText(/MT5_BOTS_ENABLED/)).toBeTruthy();
  });

  it("shows a gap and the events", async () => {
    load({ gap: { from: "2026-12-04T10:05:00+00:00", to: null } });
    page();
    expect(await screen.findByText(/Entries are paused until history fills the gap/)).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "Events" }));
    expect(screen.getByText(/start requested; loading history/)).toBeTruthy();
  });
});

describe("Strategy Studio target", () => {
  const dsl = { indicators: [{ id: "fast", type: "EMA", params: { period: 9 } }, { id: "rsi", type: "RSI", params: { period: 14 } }] } as unknown as StrategyDsl;

  it("reads the strategy's indicators on the stored bars of the chosen symbol", async () => {
    vi.mocked(api.listMt5Symbols).mockResolvedValue({ items: [{ name: "EURUSD.m", description: "Euro" } as api.Mt5Symbol], total: 1 });
    vi.mocked(api.getMt5Indicator).mockImplementation(async (_id, q) => ({ name: q.name, timeframe: "M5", params: {}, series: { value: [["t", "1.00"], ["t2", q.name === "EMA" ? "1.0803" : "55.2"]] } }));
    const onCreateBot = vi.fn();
    render(<Mt5StudioTarget dsl={dsl} strategyId="s1" versionId="v1" onCreateBot={onCreateBot} />);
    fireEvent.change(await screen.findByLabelText("Symbol"), { target: { value: "" } });
    await waitFor(() => expect(screen.getByRole("option", { name: "EURUSD.m Euro" })).toBeTruthy());
    fireEvent.change(screen.getByLabelText("Symbol"), { target: { value: "EURUSD.m" } });
    expect(await screen.findByText(/1\.0803/)).toBeTruthy();
    expect(screen.getByText(/55\.2/)).toBeTruthy();
    expect(vi.mocked(api.getMt5Indicator).mock.calls[0][1]).toMatchObject({ symbol: "EURUSD.m", name: "EMA", period: 9 });
    fireEvent.click(screen.getByRole("button", { name: "Make a bot from this version" }));
    expect(onCreateBot).toHaveBeenCalledWith({ strategyId: "s1", versionId: "v1", symbol: "EURUSD.m", timeframe: "M5" });
  });

  it("cannot make a bot from an unsaved draft", async () => {
    vi.mocked(api.listMt5Symbols).mockResolvedValue({ items: [], total: 0 });
    render(<Mt5StudioTarget dsl={dsl} strategyId="s1" versionId="" onCreateBot={vi.fn()} />);
    const button = (await screen.findByRole("button", { name: "Make a bot from this version" })) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    expect(button.title).toContain("Save a version first");
  });
});

void act;
