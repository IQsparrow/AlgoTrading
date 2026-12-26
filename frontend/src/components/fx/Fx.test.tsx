// @vitest-environment jsdom
import { showColumn } from "../ui/tableTestUtils";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../../api/fx";
import type { FxPair, FxReport, FxRun } from "../../api/fx";
import { ApiError } from "../../api/client";
import { listMt5Connections } from "../../api/mt5";
import * as strategies from "../../api/strategies";
import type { StrategyVersion } from "../../api/types";
import { FxBacktestScreen } from "./FxBacktestScreen";
import { FxChartScreen } from "./FxChartScreen";
import { FxToolsScreen } from "./FxToolsScreen";

vi.mock("../../api/fx", () => ({
  listFxPairs: vi.fn(), seedFxPairs: vi.fn(), getFxMarket: vi.fn(), sizeFxPosition: vi.fn(),
  estimateFxCosts: vi.fn(), listFxCandles: vi.fn(), createFxBacktest: vi.fn(), getFxReport: vi.fn(),
}));
vi.mock("../../api/strategies", () => ({ listStrategies: vi.fn(), listVersions: vi.fn() }));
// No MT5 connection: these tests cover the built-in pairs; broker mode is in FxBroker.test.tsx.
vi.mock("../../api/mt5", () => ({ listMt5Connections: vi.fn() }));
// The chart library needs a real canvas; the screen logic is what these tests cover.
let nearStart: () => void = () => undefined;
vi.mock("../ChartPanel", () => ({
  ChartPanel: (props: { bars: unknown[]; zone: string; priceLines?: { key: string; price: number }[]; onNearStart: () => void }) => {
    nearStart = props.onNearStart;
    const line = (key: string) => props.priceLines?.find((l) => l.key === key)?.price ?? "";
    return <div data-testid="chart" data-zone={props.zone} data-bars={props.bars.length} data-bid={line("bid")} data-ask={line("ask")} />;
  },
}));

const pair = (symbol: string, source: string, extra: Partial<FxPair> = {}): FxPair => ({
  instrument_id: symbol.toLowerCase(), symbol, name: `${symbol} name`, base_currency: symbol.slice(0, 3), quote_currency: symbol.slice(3),
  pip_size: "0.0001", point_size: "0.00001", quote_precision: 5, contract_size: 100000, lot_step: "0.01", lot_sizes: {}, typical_spread_pips: "0.8",
  data_source: source, ...extra,
});
const pairs = [pair("EURUSD", "fx_synthetic"), pair("USDJPY", "fx_csv", { pip_size: "0.01", quote_precision: 3 })];
const market = { badge: "GLOBAL-SIM", as_of: "", is_open: false, trading_day: "2026-11-30", sessions: [], closes_at: null, opens_at: "2026-11-29T22:00:00+00:00", hours: "Sunday 17:00 to Friday 17:00 New York time" };
const candles: api.FxCandleRow[] = [
  ["2026-11-26T20:00:00+00:00", "1.0800", "1.0810", "1.0790", "1.0805", "10", null, [], "0.0002"],
  ["2026-11-26T21:00:00+00:00", "1.0805", "1.0820", "1.0800", "1.0810", "10", null, [], "0.0002"],
];

beforeEach(() => {
  vi.mocked(listMt5Connections).mockResolvedValue({ items: [] });
  vi.mocked(api.listFxPairs).mockResolvedValue({ badge: "GLOBAL-SIM", data_sources: [], items: pairs });
  vi.mocked(api.getFxMarket).mockResolvedValue(market);
  vi.mocked(api.listFxCandles).mockResolvedValue(candles);
});
afterEach(() => { cleanup(); vi.resetAllMocks(); window.localStorage.clear(); });

const btn = (name: string | RegExp) => screen.getByRole("button", { name }) as HTMLButtonElement;
const field = (name: string | RegExp) => screen.getByLabelText(name) as HTMLInputElement;
const type = (name: string | RegExp, value: string) => fireEvent.change(field(name), { target: { value } });

describe("Forex pairs and chart", () => {
  it("shows the badge, the notice, market hours, bid and ask, and labels synthetic data", async () => {
    render(<FxChartScreen role="member" />);
    expect(await screen.findByText(/SYNTHETIC prices: generated for testing/)).toBeTruthy();
    expect(screen.getByText("GLOBAL-SIM")).toBeTruthy();
    expect(screen.getByText(/Simulation only\. No orders are sent to any broker\./)).toBeTruthy();
    expect(screen.getByText(/Forex closed · opens Mon 03:30 IST/)).toBeTruthy();
    await waitFor(() => expect(within(screen.getByRole("region", { name: "Bid" })).getByText("1.08090")).toBeTruthy());
    expect(within(screen.getByRole("region", { name: "Ask" })).getByText("1.08110")).toBeTruthy();
    expect(within(screen.getByRole("region", { name: "Spread" })).getByText("2.0 pips")).toBeTruthy();
    const chart = screen.getByTestId("chart");
    expect(chart.dataset.bars).toBe("2");
    expect(screen.getByRole("group", { name: "EURUSD 60m mid-price chart" })).toBeTruthy();
    expect(api.listFxCandles).toHaveBeenCalledWith("eurusd", "60m");
  });

  it("reloads bars for another pair and timeframe and drops the synthetic warning for CSV data", async () => {
    render(<FxChartScreen role="owner" />);
    await screen.findByText(/SYNTHETIC prices/);
    fireEvent.click(btn("USDJPY"));
    await waitFor(() => expect(api.listFxCandles).toHaveBeenCalledWith("usdjpy", "60m"));
    await waitFor(() => expect(screen.queryByText(/SYNTHETIC prices/)).toBeNull());
    fireEvent.change(field("Timeframe"), { target: { value: "15m" } });
    await waitFor(() => expect(api.listFxCandles).toHaveBeenCalledWith("usdjpy", "15m"));
  });

  it("lets only the owner create the default pairs when none exist", async () => {
    vi.mocked(api.listFxPairs).mockResolvedValue({ badge: "GLOBAL-SIM", data_sources: [], items: [] });
    const view = render(<FxChartScreen role="member" />);
    expect(await screen.findByText(/No Forex pairs exist yet/)).toBeTruthy();
    expect(btn("Create default pairs").disabled).toBe(true);
    expect(screen.getByText("Owner only")).toBeTruthy();
    view.unmount();

    vi.mocked(api.seedFxPairs).mockResolvedValue({ created: 2, items: pairs });
    render(<FxChartScreen role="owner" />);
    await screen.findByText(/No Forex pairs exist yet/);
    vi.mocked(api.listFxPairs).mockResolvedValue({ badge: "GLOBAL-SIM", data_sources: [], items: pairs });
    fireEvent.click(btn("Create default pairs"));
    await waitFor(() => expect(api.seedFxPairs).toHaveBeenCalledTimes(1));
    expect(await screen.findByRole("region", { name: "Forex pairs" })).toBeTruthy();
  });

  it("shows a retry when bars fail to load", async () => {
    vi.mocked(api.listFxCandles).mockRejectedValue(new ApiError(500, "HTTP_ERROR", "The server had a problem. Try again in a moment."));
    render(<FxChartScreen role="owner" />);
    expect(await screen.findByText("The server had a problem. Try again in a moment.")).toBeTruthy();
    vi.mocked(api.listFxCandles).mockResolvedValue(candles);
    fireEvent.click(btn("Retry"));
    await waitFor(() => expect(screen.getByTestId("chart").dataset.bars).toBe("2"));
  });
});

describe("Forex sample: older bars", () => {
  it("loads older bars when the chart is scrolled to its start, and stops when there are none", async () => {
    render(<FxChartScreen role="member" />);
    await waitFor(() => expect(screen.getByTestId("chart").dataset.bars).toBe("2"));
    vi.mocked(api.listFxCandles).mockResolvedValueOnce([["2026-11-26T19:00:00+00:00", "1.0790", "1.0800", "1.0780", "1.0800", "10", null, [], "0.0002"]]);
    nearStart();
    await waitFor(() => expect(screen.getByTestId("chart").dataset.bars).toBe("3"));
    expect(api.listFxCandles).toHaveBeenLastCalledWith("eurusd", "60m", { to: "2026-11-26T19:59:59.000Z" });
    vi.mocked(api.listFxCandles).mockResolvedValueOnce([]);
    nearStart();
    await waitFor(() => expect(api.listFxCandles).toHaveBeenLastCalledWith("eurusd", "60m", { to: "2026-11-26T18:59:59.000Z" }));
    const asked = vi.mocked(api.listFxCandles).mock.calls.length;
    await waitFor(() => { nearStart(); expect(vi.mocked(api.listFxCandles).mock.calls.length).toBe(asked); });
    expect(screen.getByTestId("chart").dataset.bars).toBe("3");
  });
});

describe("Forex chart time zone", () => {
  it("shows UTC by default, labels the axis and switches to IST", async () => {
    render(<FxChartScreen role="member" />);
    await waitFor(() => expect(screen.getByTestId("chart").dataset.bars).toBe("2"));
    expect(screen.getByTestId("chart").dataset.zone).toBe("UTC");
    expect(screen.getByText("Time axis: UTC")).toBeTruthy();
    expect(btn("UTC").getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(btn("IST"));
    expect(screen.getByTestId("chart").dataset.zone).toBe("IST");
    expect(screen.getByText("Time axis: IST (UTC+05:30)")).toBeTruthy();
    expect(btn("IST").getAttribute("aria-pressed")).toBe("true");
    expect(api.listFxCandles).toHaveBeenCalledTimes(1); // the zone is display only
  });
});

describe("Forex bar replay", () => {
  const series: api.FxCandleRow[] = ["20", "21", "22", "23"].map((hour, i) => [
    `2026-11-26T${hour}:00:00+00:00`, "1.08", "1.09", "1.07", `1.08${i}0`, "10", null, [], `0.000${2 * (i + 1)}`,
  ]);
  const ms = (iso: string) => Date.parse(iso);
  function serve() {
    vi.mocked(api.listFxCandles).mockImplementation((_id, _tf, range = {}) => {
      let rows = series;
      if (range.from !== undefined) rows = rows.filter((r) => ms(r[0]) >= ms(range.from as string));
      if (range.to !== undefined) rows = rows.filter((r) => ms(r[0]) <= ms(range.to as string));
      return Promise.resolve(range.to !== undefined ? rows.slice(-(range.limit ?? 500)) : rows.slice(0, range.limit ?? 500));
    });
  }
  const bid = () => within(screen.getByRole("region", { name: "Bid" }));
  const ask = () => within(screen.getByRole("region", { name: "Ask" }));
  const bars = () => screen.getByTestId("chart").dataset.bars;

  async function startAt(date: string) {
    render(<FxChartScreen role="member" />);
    await waitFor(() => expect(bars()).toBe("4"));
    fireEvent.click(btn(/^Replay$/)); // the replay row opens from the toolbar
    fireEvent.change(field("Replay start date (UTC)"), { target: { value: date } });
    fireEvent.click(btn(/Start/));
    await screen.findByText(/bars after the cursor are hidden/);
  }

  it("starts at the first bar of the chosen UTC day and shows no later bar", async () => {
    serve();
    await startAt("2026-11-26");
    await waitFor(() => expect(bars()).toBe("1"));
    expect(screen.getByText(/at 26 Nov 2026, 20:00 UTC/)).toBeTruthy();
    expect(vi.mocked(api.listFxCandles)).toHaveBeenCalledWith("eurusd", "60m", { from: "2026-11-26T00:00:00Z", limit: 1 });
    expect(vi.mocked(api.listFxCandles)).toHaveBeenCalledWith("eurusd", "60m", { to: "2026-11-26T20:00:00.000Z" });
  });

  it("makes bid and ask follow the cursor bar through steps forward and back, and the live bar again after exit", async () => {
    serve();
    await startAt("2026-11-26");
    await waitFor(() => expect(bars()).toBe("1"));
    expect(bid().getByText("1.07990")).toBeTruthy(); // mid 1.0800, spread 0.0002
    expect(ask().getByText("1.08010")).toBeTruthy();
    fireEvent.click(btn("Step forward"));
    await waitFor(() => expect(bars()).toBe("2"));
    expect(bid().getByText("1.08080")).toBeTruthy(); // mid 1.0810, spread 0.0004
    expect(ask().getByText("1.08120")).toBeTruthy();
    expect(screen.getByText(/Ask minus bid on the cursor bar/)).toBeTruthy();
    expect(Number(screen.getByTestId("chart").dataset.ask)).toBeCloseTo(1.0812, 6);
    fireEvent.click(btn("Step back"));
    expect(bars()).toBe("1");
    expect(bid().getByText("1.07990")).toBeTruthy();
    fireEvent.click(btn(/Exit replay/));
    expect(bars()).toBe("4");
    expect(bid().getByText("1.08260")).toBeTruthy(); // newest: mid 1.0830, spread 0.0008
    expect(screen.queryByText(/bars after the cursor are hidden/)).toBeNull();
  });

  it("asks only for the one bar after the cursor on each step and never for a later range", async () => {
    serve();
    await startAt("2026-11-26");
    await waitFor(() => expect(bars()).toBe("1"));
    vi.mocked(api.listFxCandles).mockClear();
    fireEvent.click(btn("Step forward"));
    await waitFor(() => expect(bars()).toBe("2"));
    expect(vi.mocked(api.listFxCandles).mock.calls).toEqual([["eurusd", "60m", { from: "2026-11-26T20:00:01.000Z", limit: 1 }]]);
  });

  it("says so when no bar exists on or after the date, and stays on the live chart", async () => {
    serve();
    render(<FxChartScreen role="member" />);
    await waitFor(() => expect(bars()).toBe("4"));
    fireEvent.click(btn(/^Replay$/)); // the replay row opens from the toolbar
    fireEvent.change(field("Replay start date (UTC)"), { target: { value: "2026-12-30" } });
    fireEvent.click(btn(/Start/));
    expect(await screen.findByText("No bars on or after 2026-12-30 (UTC)")).toBeTruthy();
    expect(bars()).toBe("4");
    expect(screen.queryByText(/bars after the cursor are hidden/)).toBeNull();
  });

  it("ends the replay when another pair is chosen", async () => {
    serve();
    await startAt("2026-11-26");
    await waitFor(() => expect(bars()).toBe("1"));
    fireEvent.click(btn("USDJPY"));
    await waitFor(() => expect(screen.queryByText(/bars after the cursor are hidden/)).toBeNull());
    await waitFor(() => expect(bars()).toBe("4"));
  });

  it("shows the cursor time in IST when IST is chosen", async () => {
    serve();
    await startAt("2026-11-26");
    await waitFor(() => expect(bars()).toBe("1"));
    fireEvent.click(btn("IST"));
    expect(screen.getByText(/at 27 Nov 2026, 01:30 IST/)).toBeTruthy();
  });
});

describe("Forex calculators", () => {
  it("sends the size request as strings and shows the result in the account currency", async () => {
    vi.mocked(api.sizeFxPosition).mockResolvedValue({
      symbol: "EURUSD", account_currency: "INR", lots: "0.4", units: "40000", stop_pips: "25", pip_value_per_lot: "831.39", risk_asked: "5000.00",
      risk_amount: "4988.34", too_small: false, notional: "1876374.00", margin: "37527.48", rates_used: { USDINR: "83.139000" }, data_source: "fx_synthetic",
    });
    render(<FxToolsScreen />);
    await screen.findByRole("region", { name: "Position size" });
    type("Account equity", "500000");
    type("Account currency", "inr");
    type(/Stop distance/, "25");
    fireEvent.click(btn("Calculate size"));
    const result = within(await screen.findByRole("region", { name: "Size result" }));
    expect(api.sizeFxPosition).toHaveBeenCalledWith({ instrument_id: "eurusd", equity: "500000", risk_percent: "1", stop_pips: "25", account_currency: "INR", leverage: "30" });
    expect(result.getByText("0.40 lots")).toBeTruthy();
    expect(result.getByText("INR 4,988.34")).toBeTruthy();
    expect(result.getByText(/You asked for INR 5,000.00/)).toBeTruthy();
    expect(result.getByText(/Conversion uses SYNTHETIC prices/)).toBeTruthy();
    expect(result.getByText(/USDINR 83.139000/)).toBeTruthy();
  });

  it("stops a bad size form before any request and says when the account is too small", async () => {
    render(<FxToolsScreen />);
    await screen.findByRole("region", { name: "Position size" });
    fireEvent.click(btn("Calculate size"));
    expect(await screen.findByText("Account equity is required.")).toBeTruthy();
    expect(api.sizeFxPosition).not.toHaveBeenCalled();

    vi.mocked(api.sizeFxPosition).mockResolvedValue({
      symbol: "EURUSD", account_currency: "USD", lots: "0.00", units: "0", stop_pips: "500", pip_value_per_lot: "10.00", risk_asked: "1.00",
      risk_amount: "0.00", too_small: true, notional: "0.00", margin: null, rates_used: {}, data_source: "fx_csv",
    });
    type("Account equity", "100");
    type(/Stop distance/, "500");
    fireEvent.click(btn("Calculate size"));
    expect(await screen.findByText(/too small for this stop/)).toBeTruthy();
  });

  it("estimates a round trip with only the filled cost fields", async () => {
    vi.mocked(api.estimateFxCosts).mockResolvedValue({
      symbol: "EURUSD", account_currency: "USD", spread_pips_used: "0.8", model: {}, model_hash: "abc",
      costs: { spread: "4.00", slippage: "0.00", commission: "3.50", swap: "12.00", nights: 4, charged: "15.50", total: "19.50" },
    });
    render(<FxToolsScreen />);
    const card = within(await screen.findByRole("region", { name: "Trade cost" }));
    fireEvent.change(card.getByLabelText("Lots"), { target: { value: "0.5" } });
    fireEvent.change(card.getByLabelText("Entry time (UTC)"), { target: { value: "2026-11-24T12:00" } });
    fireEvent.change(card.getByLabelText("Exit time (UTC)"), { target: { value: "2026-11-26T12:00" } });
    fireEvent.change(card.getByLabelText("Commission per lot"), { target: { value: "3.5" } });
    fireEvent.change(card.getByLabelText(/Swap long/), { target: { value: "-0.6" } });
    fireEvent.click(btn("Estimate cost"));
    const table = within(await screen.findByRole("region", { name: "Cost estimate" }));
    expect(api.estimateFxCosts).toHaveBeenCalledWith({
      instrument_id: "eurusd", side: "BUY", lots: "0.5", entry_ts: "2026-11-24T12:00:00Z", exit_ts: "2026-11-26T12:00:00Z", account_currency: "USD",
      model: { commission_per_lot: "3.5", commission_currency: "USD", swap_long_pips: "-0.6" },
    });
    expect(table.getByText("USD 12.00")).toBeTruthy();
    expect(table.getByText(/4 nights; negative is a credit/)).toBeTruthy();
    expect(table.getByText("USD 19.50")).toBeTruthy();
  });

  it("refuses an exit before the entry", async () => {
    render(<FxToolsScreen />);
    const card = within(await screen.findByRole("region", { name: "Trade cost" }));
    fireEvent.change(card.getByLabelText("Entry time (UTC)"), { target: { value: "2026-11-26T12:00" } });
    fireEvent.change(card.getByLabelText("Exit time (UTC)"), { target: { value: "2026-11-24T12:00" } });
    fireEvent.click(btn("Estimate cost"));
    expect(await screen.findByText("The exit must not be before the entry.")).toBeTruthy();
    expect(api.estimateFxCosts).not.toHaveBeenCalled();
  });
});

describe("Forex backtest", () => {
  const version = { id: "ver2", strategy_id: "s1", version_int: 2, dsl_schema_version: "1.4", validated: true, created_at: "", dsl_json: { context: { timeframe: "60m" } } } as unknown as StrategyVersion;
  const older = { ...version, id: "ver1", version_int: 1 } as StrategyVersion;
  const run: FxRun = {
    id: "run1", instrument_id: "eurusd", timeframe: "60m", from_ts: "", to_ts: "", created_at: "", result_sha256: "0123456789abcdef0123",
    cost_model: { model_id: "fx_sim_v1", model_hash: "feedbeef" }, data_snapshot: { data_source: "fx_synthetic" },
    config: { symbol: "EURUSD", account_currency: "INR", leverage: "30" },
    metrics: { net_pnl: "-68168.88", final_equity: "431831.12", initial_capital: "500000.00", number_of_trades: 1, win_rate: "0.000000", max_drawdown: "0.234883" },
    costs_itemized: { commission: "1112.04", swap: "5720.49", total: "6832.53", spread: "1692.31", slippage: "0.00", total_with_spread: "8524.84" },
  };
  const report: FxReport = {
    run_id: "run1", stopped_out: false, skipped: [{ ts: "2026-11-20T10:00:00+00:00", reason: "entry refused: spread 3 pips is above the limit of 1 pips" }],
    equity_curve: [{ ts: "2026-11-19T22:00:00+00:00", equity: "500000.00" }, { ts: "2026-11-26T22:00:00+00:00", equity: "431831.12" }],
    trades: [{
      seq: 1, qty: 191000, lots: "1.91", side: "BUY", entry_ts: "2026-11-19T22:15:00+00:00", entry_price: "0.944170", exit_ts: "2026-11-26T22:00:00+00:00",
      exit_price: "0.940310", exit_reason: "end of test", pips: "-38.6", gross_pnl: "-61336.35", costs: "6832.53", net_pnl: "-68168.88", margin: "499856.63",
      fx_costs: { commission: "1112.04", swap: "5720.49", nights: 6, spread: "1692.31", slippage: "0.00" },
    }],
  };

  beforeEach(() => {
    vi.mocked(strategies.listStrategies).mockResolvedValue([{ id: "s1", name: "Trend", description: "", created_at: "" }]);
    vi.mocked(strategies.listVersions).mockResolvedValue([older, version]);
  });

  async function fill() {
    render(<FxBacktestScreen />);
    await screen.findByRole("form", { name: "Backtest settings" });
    await waitFor(() => expect(field("Version").value).toBe("ver2"));
    type("From (UTC date)", "2026-11-01");
    type("To (UTC date)", "2026-11-27");
  }

  it("picks the newest version, sends Forex options as strings and shows the result in the account currency", async () => {
    vi.mocked(api.createFxBacktest).mockResolvedValue(run);
    vi.mocked(api.getFxReport).mockResolvedValue(report);
    await fill();
    type("Starting capital", "500000");
    type("Account currency", "inr");
    fireEvent.click(field(/Close positions before the weekend/));
    type("Commission per lot", "3.5");
    fireEvent.click(btn("Run backtest"));
    const result = within(await screen.findByRole("region", { name: "Backtest result" }));
    expect(api.createFxBacktest).toHaveBeenCalledWith({
      strategy_version_id: "ver2", instrument_id: "eurusd", from_ts: "2026-11-01T00:00:00Z", to_ts: "2026-11-27T23:59:59Z", initial_capital: "500000",
      fx: { account_currency: "INR", leverage: "30", flatten_before_weekend: true, cost_model: { commission_per_lot: "3.5", commission_currency: "USD" } },
    });
    expect(result.getByText(/SYNTHETIC prices: this result tests the rules/)).toBeTruthy();
    expect(result.getByText("INR 431,831.12")).toBeTruthy();
    expect(result.getByText("23.49%")).toBeTruthy();
    const costs = within(result.getByRole("region", { name: "Forex costs" }));
    expect(costs.getByText("INR 6,832.53")).toBeTruthy();
    expect(costs.getAllByText("included in the fill prices").length).toBe(2);
    const trades = within(await result.findByRole("region", { name: "Forex trades" }));
    showColumn("Forex trades", "Entry price");
    showColumn("Forex trades", "Exit reason");
    expect(trades.getByText("1.91")).toBeTruthy();
    expect(trades.getByText("0.94417")).toBeTruthy();
    expect(trades.getByText("End of test")).toBeTruthy();
    expect(result.getByText(/Entries not taken \(1\)/)).toBeTruthy();
    expect(result.getByRole("img", { name: "Equity over the test" })).toBeTruthy();
  });

  it("stops a bad form before any request", async () => {
    render(<FxBacktestScreen />);
    await screen.findByRole("form", { name: "Backtest settings" });
    type("Leverage", "900");
    fireEvent.click(btn("Run backtest"));
    expect(await screen.findByText("Leverage must be between 1 and 500.")).toBeTruthy();
    expect(screen.getAllByText("Enter the date as YYYY-MM-DD.").length).toBe(2);
    expect(api.createFxBacktest).not.toHaveBeenCalled();
  });

  it("shows a refusal from the server and a stop-out warning", async () => {
    vi.mocked(api.createFxBacktest).mockRejectedValueOnce(new ApiError(422, "BACKTEST_REFUSED", "no rate to convert EUR to SEK: no stored pair gives that rate at the start of the test"));
    await fill();
    fireEvent.click(btn("Run backtest"));
    expect(await screen.findByText(/no rate to convert EUR to SEK/)).toBeTruthy();

    vi.mocked(api.createFxBacktest).mockResolvedValue(run);
    vi.mocked(api.getFxReport).mockResolvedValue({ ...report, stopped_out: true, trades: [], skipped: [] });
    fireEvent.click(btn("Run backtest"));
    expect(await screen.findByText(/The account was stopped out/)).toBeTruthy();
    expect(await screen.findByText("No trades in this test.")).toBeTruthy();
  });

  it("shows the backtest-only refusal in plain words when the strategy uses partial exits or legs", async () => {
    vi.mocked(api.createFxBacktest).mockRejectedValueOnce(new ApiError(422, "BACKTEST_ONLY_FEATURE", "this strategy uses multi-leg options, which run in the Indian backtest only; the Forex simulator does not support them yet (docs/28)", { features: ["multi-leg options"] }));
    await fill();
    fireEvent.click(btn("Run backtest"));
    const text = await screen.findByText(/^Backtest only: this strategy uses multi-leg options/);
    expect(text.textContent).toContain("Used here: multi-leg options.");
    expect(text.textContent).toContain("Run it from Backtests instead.");
  });

  it("says what is missing when there are no strategies", async () => {
    vi.mocked(strategies.listStrategies).mockResolvedValue([]);
    render(<FxBacktestScreen />);
    expect(await screen.findByText(/No Forex strategies yet/)).toBeTruthy();
    expect(screen.queryByRole("form", { name: "Backtest settings" })).toBeNull();
  });
});
