/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as fx from "../../api/fx";
import type { FxPair, FxReport, FxRun } from "../../api/fx";
import * as mt5 from "../../api/mt5";
import type { Mt5Connection, Mt5SeriesItem } from "../../api/mt5";
import * as strategies from "../../api/strategies";
import type { StrategyVersion } from "../../api/types";
import { FxBacktestScreen } from "./FxBacktestScreen";

vi.mock("../../api/mt5", () => ({ listMt5Connections: vi.fn(), listMt5Series: vi.fn() }));
vi.mock("../../api/fx", () => ({ listFxPairs: vi.fn(), createFxBacktest: vi.fn(), getFxReport: vi.fn() }));
vi.mock("../../api/strategies", () => ({ listStrategies: vi.fn(), listVersions: vi.fn() }));

const conn = (over: Partial<Mt5Connection> = {}): Mt5Connection => ({
  id: "c1", label: "Demo A", state: "online", last_seen_at: "", bridge_version: "0.4.1", is_demo: true,
  account: { login: "1", server: "S", currency: "EUR", trade_mode: "demo", leverage: 100, balance: "10000.00", equity: "10000.00" },
  terminal: { build: 1, connected: true, trade_allowed: true, company: "c" }, quote: null, orders_allowed: false, orders_note: "", created_at: "", ...over,
});

const series = (over: Partial<Mt5SeriesItem> = {}): Mt5SeriesItem => ({
  instrument_id: "series-eur", symbol: "EURUSD.m", description: "", refusal: null,
  timeframes: [{ timeframe: "H1", bars: 96, from: "2026-01-05T00:00:00+00:00", to: "2026-01-08T23:00:00+00:00" }], ...over,
});

const version = (timeframe: string) =>
  ({ id: "ver1", strategy_id: "s1", version_int: 1, dsl_schema_version: "1.4", validated: true, created_at: "", dsl_json: { context: { timeframe } } }) as unknown as StrategyVersion;

const run: FxRun = {
  id: "run1", instrument_id: "series-eur", timeframe: "60m", from_ts: "", to_ts: "", created_at: "", result_sha256: "0123456789abcdef0123",
  cost_model: { model_id: "fx_sim_v1", model_hash: "feedbeef" },
  data_snapshot: { data_source: "fx_mt5", symbol_settings: { digits: 5 }, conversion_symbols: [{ symbol: "EURUSD.m" }] },
  config: { symbol: "EURUSD.m", source: "fx_mt5", account_currency: "EUR", leverage: "100", calc_mode: "0 FOREX", swap_mode: "1 POINTS" },
  metrics: { net_pnl: "120.50", final_equity: "10120.50", initial_capital: "10000.00", number_of_trades: 1, win_rate: "1.000000", max_drawdown: "0.010000" },
  costs_itemized: { commission: "0.00", swap: "6.50", total: "6.50", spread: "20.00", slippage: "0.00", total_with_spread: "26.50" },
};
const report: FxReport = {
  run_id: "run1", stopped_out: false, skipped: [],
  equity_curve: [{ ts: "2026-01-06T00:00:00+00:00", equity: "10000.00" }, { ts: "2026-01-07T00:00:00+00:00", equity: "10120.50" }],
  trades: [{
    seq: 1, qty: 100000, lots: "1.00", side: "BUY", entry_ts: "2026-01-06T01:00:00+00:00", entry_price: "1.10010", exit_ts: "2026-01-06T09:00:00+00:00",
    exit_price: "1.10130", exit_reason: "target hit", pips: "12.0", gross_pnl: "127.00", costs: "6.50", net_pnl: "120.50", margin: "1100.10",
    fx_costs: { commission: "0.00", swap: "6.50", nights: 1, spread: "20.00", slippage: "0.00" },
  }],
};

const btn = (name: string | RegExp) => screen.getByRole("button", { name }) as HTMLButtonElement;
const field = (name: string | RegExp) => screen.getByLabelText(name) as HTMLInputElement;

beforeEach(() => {
  vi.mocked(mt5.listMt5Connections).mockResolvedValue({ items: [conn()] });
  vi.mocked(mt5.listMt5Series).mockResolvedValue({ items: [series()] });
  vi.mocked(fx.listFxPairs).mockResolvedValue({ badge: "GLOBAL-SIM", data_sources: [], items: [{ instrument_id: "sample-eur", symbol: "EURUSD", name: "Euro / US Dollar", quote_precision: 5 } as FxPair] });
  vi.mocked(strategies.listStrategies).mockResolvedValue([{ id: "s1", name: "Trend", description: "", created_at: "" }]);
  vi.mocked(strategies.listVersions).mockResolvedValue([version("60m")]);
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

async function ready() {
  render(<FxBacktestScreen />);
  await screen.findByRole("form", { name: "Backtest settings" });
  await waitFor(() => expect(field("Version").value).toBe("ver1"));
  await waitFor(() => expect(field("Symbol").value).toBe("series-eur"));
}

describe("Forex backtest on broker symbols", () => {
  it("starts with the connection's account currency and leverage, hides spread and swap, and sends the series id", async () => {
    vi.mocked(fx.createFxBacktest).mockResolvedValue(run);
    vi.mocked(fx.getFxReport).mockResolvedValue(report);
    await ready();
    await waitFor(() => expect(field("Account currency").value).toBe("EUR"));
    expect(field("Leverage").value).toBe("100");
    expect(screen.queryByLabelText("Spread (pips)")).toBeNull();
    expect(screen.queryByLabelText(/Swap long/)).toBeNull();
    expect(screen.getByText("H1: 96 bars")).toBeTruthy();
    fireEvent.change(field("From (UTC date)"), { target: { value: "2026-01-06" } });
    fireEvent.change(field("To (UTC date)"), { target: { value: "2026-01-08" } });
    fireEvent.change(field("Commission per lot"), { target: { value: "3.5" } });
    fireEvent.click(btn("Run backtest"));
    const result = within(await screen.findByRole("region", { name: "Backtest result" }));
    expect(fx.createFxBacktest).toHaveBeenCalledWith({
      strategy_version_id: "ver1", instrument_id: "series-eur", from_ts: "2026-01-06T00:00:00Z", to_ts: "2026-01-08T23:59:59Z", initial_capital: "10000",
      fx: { account_currency: "EUR", leverage: "100", flatten_before_weekend: false, cost_model: { commission_per_lot: "3.5", commission_currency: "USD" } },
    });
    // Profit, spread cost and swap, each on its own, in the account currency.
    expect(result.getByText("MT5 BROKER DATA")).toBeTruthy();
    expect(result.queryByText(/SYNTHETIC prices/)).toBeNull();
    expect(within(result.getByRole("region", { name: "Net profit" })).getByText(/120\.50/)).toBeTruthy();
    expect(within(result.getByRole("region", { name: "Spread cost" })).getByText("EUR 20.00")).toBeTruthy();
    expect(within(result.getByRole("region", { name: "Swap" })).getByText("EUR 6.50")).toBeTruthy();
    expect(result.getByText(/calculation mode 0 FOREX, swap mode 1 POINTS/)).toBeTruthy();
    expect(result.getByText(/Converted to EUR with EURUSD.m/)).toBeTruthy();
  });

  it("says to load history from Forex > Markets when the strategy's timeframe has no stored bars", async () => {
    vi.mocked(strategies.listVersions).mockResolvedValue([version("15m")]);
    await ready();
    expect(await screen.findByText(/EURUSD.m has no stored M15 bars. Load M15 history from Forex > Markets/)).toBeTruthy();
    expect(btn("Run backtest").disabled).toBe(true);
  });

  it("says so when a symbol's modes are not supported, and does not run it", async () => {
    vi.mocked(mt5.listMt5Series).mockResolvedValue({ items: [series({ symbol: "AAPL.m", refusal: "calculation mode 32 is not supported by the backtest" })] });
    render(<FxBacktestScreen />);
    await screen.findByRole("form", { name: "Backtest settings" });
    expect(await screen.findByText(/AAPL.m cannot be backtested: calculation mode 32 is not supported/)).toBeTruthy();
    await waitFor(() => expect(btn("Run backtest").disabled).toBe(true));
  });

  it("with no stored bars at all, points to Forex > Markets and still offers the labelled sample pairs", async () => {
    vi.mocked(mt5.listMt5Series).mockResolvedValue({ items: [] });
    render(<FxBacktestScreen />);
    await screen.findByRole("form", { name: "Backtest settings" });
    const symbol = field("Symbol") as unknown as HTMLSelectElement;
    expect(Array.from(symbol.options).map((o) => o.text)).toContain("None yet: load history from Forex > Markets");
    await waitFor(() => expect(symbol.value).toBe("sample-eur"));
    expect(screen.getByText(/Offline sample: synthetic prices made for testing/)).toBeTruthy();
    // A sample pair starts from the sample defaults, not the account's, and still offers spread and swap.
    expect(field("Account currency").value).toBe("USD");
    expect(field("Leverage").value).toBe("30");
    expect(screen.getByLabelText("Spread (pips)")).toBeTruthy();
  });

  it("caps the starting leverage at what a backtest allows", async () => {
    vi.mocked(mt5.listMt5Connections).mockResolvedValue({ items: [conn({ account: { ...conn().account!, leverage: 2000 } })] });
    await ready();
    await waitFor(() => expect(field("Leverage").value).toBe("500"));
  });

  it("lists Forex strategies only", async () => {
    vi.mocked(strategies.listStrategies).mockResolvedValue([
      { id: "o", name: "Option one", description: "", created_at: "", markets: ["india"] },
      { id: "s1", name: "Euro one", description: "", created_at: "", markets: ["forex"] }]);
    render(<FxBacktestScreen />);
    const pick = (await screen.findByLabelText("Strategy")) as HTMLSelectElement;
    expect([...pick.options].map((o) => o.text)).toEqual(["Euro one"]);
    expect(pick.value).toBe("s1");
  });

  it("opens on the version that was clicked in Strategies, not on the first strategy", async () => {
    vi.mocked(strategies.listStrategies).mockResolvedValue([
      { id: "s1", name: "Trend", description: "", created_at: "" }, { id: "s2", name: "New one", description: "", created_at: "" }]);
    vi.mocked(strategies.listVersions).mockResolvedValue([
      { ...version("60m"), id: "n1", version_int: 1 }, { ...version("60m"), id: "n2", version_int: 2 }]);
    render(<FxBacktestScreen target={{ strategyId: "s2", versionId: "n1" }} />);
    await waitFor(() => expect((screen.getByLabelText("Version") as HTMLSelectElement).value).toBe("n1"));
    expect((screen.getByLabelText("Strategy") as HTMLSelectElement).value).toBe("s2");
    expect(strategies.listVersions).toHaveBeenLastCalledWith("s2");
  });

  it("with two connections, reloads the symbols of the one chosen", async () => {
    vi.mocked(mt5.listMt5Connections).mockResolvedValue({ items: [conn(), conn({ id: "c2", label: "Demo B" })] });
    await ready();
    vi.mocked(mt5.listMt5Series).mockResolvedValue({ items: [series({ instrument_id: "series-b", symbol: "XAUUSD.m" })] });
    fireEvent.change(field("Connection"), { target: { value: "c2" } });
    await waitFor(() => expect(mt5.listMt5Series).toHaveBeenLastCalledWith("c2"));
    await waitFor(() => expect(field("Symbol").value).toBe("series-b"));
  });
});
