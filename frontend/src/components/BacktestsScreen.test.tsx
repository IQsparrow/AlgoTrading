// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { apiRequest } from "../api/client";
import * as bt from "../api/backtests";
import { listStrategies, listVersions } from "../api/strategies";
import type { BacktestRun, BacktestTrade, StrategyVersion } from "../api/types";
import { BacktestsScreen } from "./BacktestsScreen";

vi.mock("../api/client", () => ({ apiRequest: vi.fn(), errorMessage: (e: Error) => e.message }));
vi.mock("../api/strategies", () => ({ listStrategies: vi.fn(), listVersions: vi.fn() }));
vi.mock("../api/sweeps", () => ({ createSweep: vi.fn(), getSweepLimits: vi.fn().mockResolvedValue({ max_parameters: 3, max_values: 10, max_combinations: 100, rank_by: [] }), listSweeps: vi.fn(), getSweep: vi.fn() }));
vi.mock("../api/backtests", () => ({ createBacktest: vi.fn(), getBacktestReport: vi.fn(), getBacktestTrades: vi.fn() }));
vi.mock("lightweight-charts", () => ({
  createChart: () => ({
    addLineSeries: () => ({ setData: vi.fn() }),
    timeScale: () => ({ fitContent: vi.fn() }),
    applyOptions: vi.fn(),
    remove: vi.fn(),
  }),
}));

const version = { id: "v1", strategy_id: "s1", version_int: 1, dsl_schema_version: "1.3", validated: true, created_at: "", dsl_json: {} } as unknown as StrategyVersion;
const instrument = { id: "i1", symbol: "NIFTY 50", exchange: "NSE", segment: "INDEX", name: "Nifty", lot_size: 1, tick_size: "0.05", active: true, data_source: "synthetic" };
const trade = (seq: number, exit_reason: string, pnl: string): BacktestTrade => ({
  seq, side: "LONG", qty: 1, entry_ts: "2025-11-24T04:00:00Z", entry_price: "100", exit_ts: "2025-11-24T05:00:00Z", exit_price: "101",
  exit_reason, gross_pnl: pnl, costs: "1.5", pnl, mae: "0", mfe: "0", margin: null, costs_json: { buy: {}, sell: {} },
});
const run = (over: Partial<BacktestRun> = {}): BacktestRun => ({
  id: "r1", strategy_version_id: "v1", instrument_id: "i1", timeframe: "5m", from_ts: "", to_ts: "", status: "DONE",
  cost_model: { model_id: "in_fno_v1", rate_set: "v3 April", rates_status: "RATES_TO_REVIEW" }, config: {}, data_snapshot: {},
  result_sha256: "abc", created_at: "", finished_at: "",
  metrics: { net_pnl: "1234.50", final_equity: "101234.50", win_rate: "0.5", max_drawdown: "0.0123", number_of_trades: 4, total_costs: "6.00" },
  costs_itemized: { brokerage: "4.00", stt: "2.00", total: "6.00" }, ...over,
});

async function runIt() {
  await screen.findByText("My strategy");
  await waitFor(() => expect((screen.getByLabelText("Strategy version") as HTMLSelectElement).value).toBe("v1"));
  fireEvent.change(screen.getByLabelText("From date"), { target: { value: "2025-11-24" } });
  fireEvent.change(screen.getByLabelText("To date"), { target: { value: "2025-11-25" } });
  await waitFor(() => expect((screen.getByRole("button", { name: "Run backtest" }) as HTMLButtonElement).disabled).toBe(false));
  fireEvent.click(screen.getByRole("button", { name: "Run backtest" }));
}

beforeEach(() => {
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} unobserve() {} });
  vi.mocked(listStrategies).mockResolvedValue([{ id: "s1", name: "My strategy", description: "", created_at: "" }]);
  vi.mocked(listVersions).mockResolvedValue([version]);
  vi.mocked(apiRequest).mockResolvedValue([instrument]);
  vi.mocked(bt.createBacktest).mockResolvedValue(run());
  vi.mocked(bt.getBacktestTrades).mockResolvedValue([
    trade(1, "trailing stop hit", "50.05"), trade(2, "time exit", "-10"), trade(3, "trailing stop hit", "0.05"), trade(4, "target hit", "20"),
  ]);
  vi.mocked(bt.getBacktestReport).mockResolvedValue({
    run_id: "r1", result_sha256: "abc", config: {}, cost_model: {}, costs_itemized: {}, metrics: {}, skipped: [], data_snapshot: {},
    equity_curve: [{ ts: "2025-11-24T04:00:00Z", equity: "100000" }, { ts: "2025-11-24T05:00:00Z", equity: "101234.50" }],
  });
});
afterEach(() => { cleanup(); vi.resetAllMocks(); vi.unstubAllGlobals(); });

describe("Backtests screen", () => {
  it("shows an empty state, then the full report with labels after a run", async () => {
    render(<BacktestsScreen />);
    expect(await screen.findByText(/then run a backtest/)).toBeTruthy();
    await runIt();
    const labels = await screen.findByLabelText("Result labels");
    expect(within(labels).getByText("SYNTHETIC")).toBeTruthy();
    expect(within(labels).getByText("Cost model in_fno_v1")).toBeTruthy();
    expect(within(labels).getByText("v3 April")).toBeTruthy();
    expect(within(labels).getByText("RATES TO REVIEW")).toBeTruthy();
    expect(screen.getByText("includes open positions at mark")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Explain" })).toBeTruthy();
    expect(screen.getByText("1.2%")).toBeTruthy(); // max drawdown, from a ratio string
    expect(screen.getByText("50.0%")).toBeTruthy(); // win rate
    const exits = screen.getByRole("region", { name: "Exits by reason" });
    expect(within(exits).getByText("Trailing stop hit")).toBeTruthy();
    expect(within(exits).getByText("Time exit")).toBeTruthy();
    expect(within(exits).getByText("+50.10")).toBeTruthy(); // 50.05 + 0.05, exactly
    expect(within(screen.getByRole("region", { name: "Itemized costs" })).getByText("Brokerage")).toBeTruthy();
    expect(within(screen.getByRole("region", { name: "Trade list" })).getAllByRole("row")).toHaveLength(5);
  });

  it("says Built-in rates and RATES REVIEWED when the run has no owner rate set", async () => {
    vi.mocked(bt.createBacktest).mockResolvedValue(run({ cost_model: { model_id: "in_fno_v1", rates_status: "REVIEWED" } }));
    render(<BacktestsScreen />);
    await runIt();
    const labels = await screen.findByLabelText("Result labels");
    expect(within(labels).getByText("Built-in rates")).toBeTruthy();
    expect(within(labels).getByText("RATES REVIEWED")).toBeTruthy();
  });

  it("shows no premium badge for a run that trades no option", async () => {
    render(<BacktestsScreen />);
    await runIt();
    const labels = await screen.findByLabelText("Result labels");
    expect(within(labels).queryByText(/PREMIUMS/)).toBeNull();
  });

  it("labels a model-premium option run and says model prices are not exchange prices", async () => {
    vi.mocked(bt.createBacktest).mockResolvedValue(run({ premium_source: { source: "MODEL", label: "Premiums priced from the synthetic underlying", reason: "No stored candles for the contract." } }));
    render(<BacktestsScreen />);
    await runIt();
    const labels = await screen.findByLabelText("Result labels");
    expect(within(labels).getByText("MODEL PREMIUMS")).toBeTruthy();
    expect(labels.querySelector('[title="Premiums priced from the synthetic underlying"]')).toBeTruthy();
    expect(screen.getByText("No stored candles for the contract. Model premiums are not exchange prices.")).toBeTruthy();
    expect(screen.getByText(/assumed implied volatility/)).toBeTruthy();
  });

  it("labels a real-premium run, with its note, and drops the assumed-IV note", async () => {
    vi.mocked(bt.createBacktest).mockResolvedValue(run({ premium_source: { source: "REAL", label: "Real premiums", note: "Every fill came from stored contract candles." } }));
    render(<BacktestsScreen />);
    await runIt();
    const labels = await screen.findByLabelText("Result labels");
    expect(within(labels).getByText("REAL PREMIUMS")).toBeTruthy();
    expect(screen.getByText("Every fill came from stored contract candles.")).toBeTruthy();
    expect(screen.queryByText(/assumed implied volatility/)).toBeNull();
  });

  it("shows a refusal as an error and keeps the form", async () => {
    vi.mocked(bt.createBacktest).mockRejectedValue(new Error("No bars in this range"));
    render(<BacktestsScreen />);
    await runIt();
    expect(await screen.findByText("No bars in this range")).toBeTruthy();
    expect(screen.queryByLabelText("Result labels")).toBeNull();
  });

  it("re-runs and reports an identical hash", async () => {
    render(<BacktestsScreen />);
    await runIt();
    fireEvent.click(await screen.findByRole("button", { name: "Re-run and compare" }));
    expect(await screen.findByText("Rerun: identical result hash")).toBeTruthy();
    expect(bt.createBacktest).toHaveBeenCalledTimes(2);
  });

  it("deploys through the callback", async () => {
    const onDeploy = vi.fn();
    render(<BacktestsScreen onDeploy={onDeploy} />);
    await runIt();
    fireEvent.click(await screen.findByRole("button", { name: "Deploy to paper" }));
    expect(onDeploy).toHaveBeenCalledOnce();
  });

  it("opens on the version it was sent, and shows an empty state with no strategies", async () => {
    const other = { ...version, id: "v2", version_int: 2 };
    vi.mocked(listVersions).mockResolvedValue([version, other]);
    render(<BacktestsScreen target={{ strategyId: "s1", versionId: "v1" }} />);
    await waitFor(() => expect((screen.getByLabelText("Strategy version") as HTMLSelectElement).value).toBe("v1"));
    cleanup();
    vi.mocked(listStrategies).mockResolvedValue([]);
    render(<BacktestsScreen />);
    expect(await screen.findByText(/No strategies yet/)).toBeTruthy();
  });

  it("retries a failed strategy list", async () => {
    vi.mocked(listStrategies).mockRejectedValueOnce(new Error("offline"));
    render(<BacktestsScreen />);
    expect(await screen.findByText("offline")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("My strategy")).toBeTruthy();
  });
});
