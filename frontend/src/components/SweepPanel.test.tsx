// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiRequest } from "../api/client";
import * as fxApi from "../api/fx";
import * as sw from "../api/sweeps";
import type { Sweep, SweepRow } from "../api/sweeps";
import { listStrategies, listVersions } from "../api/strategies";
import type { StrategyVersion } from "../api/types";
import { BacktestsScreen } from "./BacktestsScreen";

vi.mock("../api/client", async (orig) => ({ ...(await orig<typeof import("../api/client")>()), apiRequest: vi.fn() }));
vi.mock("../api/fx", () => ({ listFxPairs: vi.fn() }));
vi.mock("../api/strategies", () => ({ listStrategies: vi.fn(), listVersions: vi.fn() }));
vi.mock("../api/backtests", () => ({ createBacktest: vi.fn(), getBacktestReport: vi.fn(), getBacktestTrades: vi.fn() }));
vi.mock("../api/sweeps", () => ({ createSweep: vi.fn(), getSweepLimits: vi.fn(), listSweeps: vi.fn(), getSweep: vi.fn() }));
vi.mock("lightweight-charts", () => ({ createChart: () => ({ addLineSeries: () => ({ setData: vi.fn() }), timeScale: () => ({ fitContent: vi.fn() }), applyOptions: vi.fn(), remove: vi.fn() }) }));

const dsl = {
  dsl_schema_version: "1.3", indicators: [{ id: "ema_fast", type: "EMA", params: { period: 9 } }],
  entry: { type: "group", op: "AND", conditions: [{ type: "compare", left: "ema_fast", op: ">", right: { const: "50" } }] },
  risk: { stop_loss: { method: "percent", value: "1.5" }, target: { method: "rr", value: "2" } },
};
const version = { id: "v1", strategy_id: "s1", version_int: 1, dsl_schema_version: "1.3", validated: true, created_at: "", dsl_json: dsl } as unknown as StrategyVersion;
const instrument = { id: "i1", symbol: "NIFTY 50", exchange: "NSE", segment: "INDEX", name: "Nifty", lot_size: 1, tick_size: "0.05", active: true, data_source: "synthetic" };

const part = (net: string, trades = 4) => ({ net_return: net, net_pnl: "100", final_equity: "100100", max_drawdown: "0.02", win_rate: "0.5", profit_factor: "1.8", expectancy: "10", sharpe_like: "0.4", total_costs: "5", trades, result_sha256: "h" });
const rows: SweepRow[] = [
  { index: 0, rank: 1, out_of_sample_rank: 2, params: { "risk.stop_loss.value": "1" }, in_sample: part("0.05"), out_of_sample: part("-0.01"), refused: null },
  { index: 1, rank: 2, out_of_sample_rank: 1, params: { "risk.stop_loss.value": "2" }, in_sample: part("0.03"), out_of_sample: part("0.02"), refused: null },
  { index: 2, rank: null, out_of_sample_rank: null, params: { "risk.stop_loss.value": "3" }, in_sample: null, out_of_sample: null, refused: { stage: "validation", reason: "stop above the limit" } },
];
const sweep = (over: Partial<Sweep> = {}): Sweep => ({
  id: "w1", strategy_version_id: "v1", instrument_id: "i1", symbol: "NIFTY 50", timeframe: "5m", from_ts: "", to_ts: "", split_ts: "", rank_by: "net_return",
  combinations_tried: 3, combinations_refused: 1, best_in_sample: { index: 0, params: {} }, warning_codes: ["OUT_OF_SAMPLE_LOSS"], result_sha256: "swhash", created_at: "", finished_at: "",
  instrument_data_source: "synthetic", premium_source: null, config: {},
  split: { mode: "percent", percent: 70, split_ts: "", in_sample: { from_ts: "", to_ts: "", bars: 700, candles_sha256: "a" }, out_of_sample: { from_ts: "", to_ts: "", bars: 300, candles_sha256: "b" } },
  parameters: [{ path: "risk.stop_loss.value", values: ["1", "2", "3"], stored_value: "1.5" }], higher_is_better: true, combinations_ranked: 2,
  limits: { max_parameters: 3, max_values: 10, max_combinations: 100, rank_by: [] },
  warnings: [{ code: "OUT_OF_SAMPLE_LOSS", message: "The best in-sample row lost money on the second part." }], notes: ["Ranked on the first part only."], rows, ...over,
});

beforeEach(() => {
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} unobserve() {} });
  vi.mocked(listStrategies).mockResolvedValue([{ id: "s1", name: "My strategy", description: "", created_at: "" }]);
  vi.mocked(listVersions).mockResolvedValue([version]);
  vi.mocked(apiRequest).mockResolvedValue([instrument]);
  vi.mocked(sw.getSweepLimits).mockResolvedValue({ max_parameters: 3, max_values: 10, max_combinations: 100, rank_by: [{ metric: "net_return", higher_is_better: true }, { metric: "max_drawdown", higher_is_better: false }] });
  vi.mocked(sw.createSweep).mockResolvedValue(sweep());
  vi.mocked(fxApi.listFxPairs).mockResolvedValue({ badge: "GLOBAL-SIM", data_sources: [], items: [
    { instrument_id: "eur", symbol: "EURUSD", name: "Euro / US Dollar", base_currency: "EUR", quote_currency: "USD", pip_size: "0.0001", point_size: "0.00001", quote_precision: 5, contract_size: 100000, lot_step: "0.01", lot_sizes: {}, typical_spread_pips: "0.8", data_source: "fx_synthetic" },
  ] } as never);
});
afterEach(() => { cleanup(); vi.resetAllMocks(); vi.unstubAllGlobals(); });

async function openSweep(onUseSweepValues = vi.fn()) {
  render(<BacktestsScreen onUseSweepValues={onUseSweepValues} />);
  await screen.findByText("My strategy");
  fireEvent.click(await screen.findByRole("tab", { name: "Sweep" }));
  await waitFor(() => expect((screen.getByLabelText("Strategy version") as HTMLSelectElement).value).toBe("v1"));
  return onUseSweepValues;
}
const choose = (value: string) => fireEvent.change(screen.getByLabelText("Value"), { target: { value } });
const dates = () => {
  fireEvent.change(screen.getByLabelText("From date"), { target: { value: "2025-11-01" } });
  fireEvent.change(screen.getByLabelText("To date"), { target: { value: "2025-11-30" } });
};
const runButton = () => screen.getByRole("button", { name: "Run sweep" }) as HTMLButtonElement;
const alertText = () => screen.getAllByRole("alert").map((a) => a.textContent).join(" | ");

describe("Sweep: the form", () => {
  it("lists the sweepable values of the chosen version with what is stored now", async () => {
    await openSweep();
    const options = within(screen.getByLabelText("Value")).getAllByRole("option").map((o) => o.textContent);
    expect(options).toEqual(["Choose a value...", "ema_fast period (now 9)", "Stop loss (now 1.5)", "Target (now 2)", "Entry rule 1, right value (now 50)"]);
    expect(screen.getByText(/ranked on the first part only/i)).toBeTruthy();
  });

  it("counts combinations, fills a range, and blocks a grid over 100", async () => {
    await openSweep();
    choose("risk.stop_loss.value");
    const group = screen.getByRole("group", { name: "Sweep value 1" });
    fireEvent.change(within(group).getByLabelText("From"), { target: { value: "0.5" } });
    fireEvent.change(within(group).getByLabelText("To"), { target: { value: "1.5" } });
    fireEvent.change(within(group).getByLabelText("Step"), { target: { value: "0.5" } });
    fireEvent.click(within(group).getByRole("button", { name: "Fill values" }));
    expect((within(group).getByLabelText("Try these values") as HTMLInputElement).value).toBe("0.5, 1, 1.5");
    expect(screen.getByText(/3 combinations/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Add a value" }));
    const second = screen.getByRole("group", { name: "Sweep value 2" });
    fireEvent.change(within(second).getByLabelText("Value"), { target: { value: "risk.target.value" } });
    fireEvent.change(within(second).getByLabelText("Try these values"), { target: { value: "1,2,3,4,5,6,7,8,9,10" } });
    fireEvent.change(within(group).getByLabelText("Try these values"), { target: { value: "1,2,3,4,5,6,7,8,9,10" } });
    expect(screen.getByText(/100 combinations \(at most 100\)/)).toBeTruthy();
    expect(runButton().disabled).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Add a value" }));
    const third = screen.getByRole("group", { name: "Sweep value 3" });
    fireEvent.change(within(third).getByLabelText("Value"), { target: { value: "indicators.ema_fast.params.period" } });
    fireEvent.change(within(third).getByLabelText("Try these values"), { target: { value: "8, 9" } });
    expect(screen.getByText(/200 combinations .* is over the limit/)).toBeTruthy();
    expect(runButton().disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Add a value" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("shows a problem next to the values and sends nothing", async () => {
    await openSweep();
    dates();
    choose("indicators.ema_fast.params.period");
    fireEvent.change(screen.getByLabelText("Try these values"), { target: { value: "8.5" } });
    expect(alertText()).toContain("takes whole numbers");
    fireEvent.click(runButton());
    expect(sw.createSweep).not.toHaveBeenCalled();
  });
});

describe("Sweep: running", () => {
  async function runIt() {
    await openSweep();
    dates();
    choose("risk.stop_loss.value");
    fireEvent.change(screen.getByLabelText("Try these values"), { target: { value: "1, 2, 3" } });
    await waitFor(() => expect(runButton().disabled).toBe(false));
    fireEvent.click(runButton());
    await screen.findByLabelText("Sweep result");
  }

  it("sends decimals as text, the split as 100 minus the hold-out, and the rank", async () => {
    await openSweep();
    dates();
    choose("risk.stop_loss.value");
    fireEvent.change(screen.getByLabelText("Try these values"), { target: { value: "1, 2.5" } });
    fireEvent.change(screen.getByLabelText("Hold out the last N %"), { target: { value: "25" } });
    fireEvent.change(screen.getByLabelText("Rank by"), { target: { value: "max_drawdown" } });
    await waitFor(() => expect(runButton().disabled).toBe(false));
    fireEvent.click(runButton());
    await screen.findByLabelText("Sweep result");
    const body = vi.mocked(sw.createSweep).mock.calls[0]![0];
    expect(body).toMatchObject({
      strategy_version_id: "v1", instrument_id: "i1", from_ts: "2025-11-01T00:00:00+05:30", to_ts: "2025-11-30T23:59:59+05:30",
      parameters: [{ path: "risk.stop_loss.value", values: ["1", "2.5"] }], rank_by: "max_drawdown", split_percent: 75, initial_capital: "100000", slippage_bps: "5",
    });
    expect(body).not.toHaveProperty("split_ts");
  });

  it("shows notes and every warning first, the count, SYNTHETIC and the two column groups", async () => {
    await runIt();
    const result = screen.getByLabelText("Sweep result");
    expect(within(result).getByText("3 combinations were tried")).toBeTruthy();
    expect(within(result).getByText("SYNTHETIC")).toBeTruthy();
    expect(within(result).getByText("Ranked on the first part only.")).toBeTruthy();
    expect(within(screen.getByLabelText("Sweep warnings")).getByText("The best in-sample row lost money on the second part.")).toBeTruthy();
    expect(within(result).getByRole("columnheader", { name: "In-sample (used to rank)" })).toBeTruthy();
    expect(within(result).getByRole("columnheader", { name: "Out-of-sample (not used to rank)" })).toBeTruthy();
    expect(within(result).getByText("swhash")).toBeTruthy();
  });

  it("highlights only the row that also made money out of sample, and shows a refused row's reason", async () => {
    await runIt();
    const table = screen.getByRole("region", { name: "Sweep results" });
    const body = within(table).getAllByRole("row").slice(2);
    expect(body).toHaveLength(3);
    expect(body[0]!.className).not.toContain("sweep-row-holds");
    expect(within(body[0]!).getByText("Not confirmed")).toBeTruthy();
    expect(body[1]!.className).toContain("sweep-row-holds");
    expect(within(body[1]!).getByText("Positive out of sample")).toBeTruthy();
    expect(within(body[2]!).getByText("Refused (validation): stop above the limit")).toBeTruthy();
    expect(within(body[2]!).queryByRole("button")).toBeNull();
    expect(within(body[0]!).getByText("5.00%")).toBeTruthy(); // in-sample net return, from "0.05"
    expect(within(body[0]!).getByText("−1.00%")).toBeTruthy(); // out-of-sample loss
  });

  it("hands a row's values to the editor as a draft; the old version is untouched", async () => {
    const onUse = await openSweep();
    dates();
    choose("risk.stop_loss.value");
    fireEvent.change(screen.getByLabelText("Try these values"), { target: { value: "1, 2, 3" } });
    await waitFor(() => expect(runButton().disabled).toBe(false));
    fireEvent.click(runButton());
    await screen.findByLabelText("Sweep result");
    fireEvent.click(screen.getByRole("button", { name: "Use these values, row 2" }));
    expect(onUse).toHaveBeenCalledTimes(1);
    const draft = onUse.mock.calls[0]![0] as { strategyId: string; dsl: { risk: { stop_loss: { value: string } } }; label: string };
    expect(draft.strategyId).toBe("s1");
    expect(draft.dsl.risk.stop_loss.value).toBe("2");
    expect(draft.label).toBe("Sweep row 2");
    expect((version.dsl_json as unknown as typeof draft.dsl).risk.stop_loss.value).toBe("1.5");
  });

  it("labels real and model premiums with the wording that model prices are not exchange prices", async () => {
    vi.mocked(sw.createSweep).mockResolvedValue(sweep({ premium_source: { source: "MODEL", label: "Model premiums", reason: "No stored contract candles." }, instrument_data_source: "live" }));
    await runIt();
    const result = screen.getByLabelText("Sweep result");
    expect(within(result).getByText("MODEL PREMIUMS")).toBeTruthy();
    expect(within(result).getByText("REAL")).toBeTruthy();
    expect(within(result).getByText(/Model premiums are not exchange prices\./)).toBeTruthy();
  });

  it("shows the server's refusal as sent, and keeps no result", async () => {
    vi.mocked(sw.createSweep).mockRejectedValue(new ApiError(422, "VALIDATION_ERROR", "at most 3 parameters can be swept"));
    await openSweep();
    dates();
    choose("risk.stop_loss.value");
    fireEvent.change(screen.getByLabelText("Try these values"), { target: { value: "1" } });
    await waitFor(() => expect(runButton().disabled).toBe(false));
    fireEvent.click(runButton());
    expect(await screen.findByText("at most 3 parameters can be swept")).toBeTruthy();
    expect(screen.queryByLabelText("Sweep result")).toBeNull();
  });

  it("disables the button and says it is busy while a sweep runs", async () => {
    let finish: (s: Sweep) => void = () => undefined;
    vi.mocked(sw.createSweep).mockReturnValue(new Promise((r) => { finish = r; }));
    await openSweep();
    dates();
    choose("risk.stop_loss.value");
    fireEvent.change(screen.getByLabelText("Try these values"), { target: { value: "1" } });
    await waitFor(() => expect(runButton().disabled).toBe(false));
    fireEvent.click(runButton());
    expect(await screen.findByText("A large grid can take a while.")).toBeTruthy();
    expect((screen.getByRole("button", { name: /Sweeping/ }) as HTMLButtonElement).disabled).toBe(true);
    finish(sweep());
    await screen.findByLabelText("Sweep result");
  });
});

describe("Sweep: Forex pairs", () => {
  async function forex() {
    await openSweep();
    fireEvent.change(screen.getByLabelText("Market"), { target: { value: "forex" } });
    await screen.findByLabelText("Pair");
  }

  it("shows the pair and the Forex options instead of the instrument, lots and contract mode, with the Forex capital", async () => {
    await forex();
    expect((screen.getByLabelText("Pair") as HTMLSelectElement).value).toBe("eur");
    for (const label of ["Account currency", "Leverage", "Largest size (lots)", "From (UTC date)", "To (UTC date)", "Spread (pips)"]) expect(screen.getByLabelText(label)).toBeTruthy();
    expect(screen.getByLabelText(/Close positions before the weekend/)).toBeTruthy();
    for (const label of ["Instrument", "Contract mode", "Lots", "Slippage bps"]) expect(screen.queryByLabelText(label)).toBeNull();
    expect((screen.getByLabelText("Starting capital") as HTMLInputElement).value).toBe("10000");
    fireEvent.change(screen.getByLabelText("Market"), { target: { value: "india" } });
    expect(screen.getAllByLabelText("Instrument").length).toBeGreaterThan(0);
    expect((screen.getByLabelText("Initial capital") as HTMLInputElement).value).toBe("100000");
  });

  it("sends the pair, UTC days and the Forex options as strings, and no Indian-only fields", async () => {
    vi.mocked(sw.createSweep).mockResolvedValue(sweep({ config: { fx: { account_currency: "USD" } } }));
    await forex();
    fireEvent.change(screen.getByLabelText("From (UTC date)"), { target: { value: "2026-11-02" } });
    fireEvent.change(screen.getByLabelText("To (UTC date)"), { target: { value: "2026-11-20" } });
    fireEvent.change(screen.getByLabelText("Account currency"), { target: { value: "inr" } });
    fireEvent.change(screen.getByLabelText("Commission per lot"), { target: { value: "3.5" } });
    fireEvent.click(screen.getByLabelText(/Close positions before the weekend/));
    choose("risk.stop_loss.value");
    fireEvent.change(screen.getByLabelText("Try these values"), { target: { value: "1, 2.5" } });
    await waitFor(() => expect(runButton().disabled).toBe(false));
    fireEvent.click(runButton());
    const result = await screen.findByLabelText("Sweep result");
    const body = vi.mocked(sw.createSweep).mock.calls[0]![0];
    expect(body).toMatchObject({
      strategy_version_id: "v1", instrument_id: "eur", from_ts: "2026-11-02T00:00:00Z", to_ts: "2026-11-20T23:59:59Z", initial_capital: "10000",
      fx: { account_currency: "INR", leverage: "30", flatten_before_weekend: true, cost_model: { commission_per_lot: "3.5", commission_currency: "USD" } },
      parameters: [{ path: "risk.stop_loss.value", values: ["1", "2.5"] }], split_percent: 70,
    });
    for (const key of ["slippage_bps", "cost_model", "contract_mode", "lots"]) expect(body).not.toHaveProperty(key);
    expect(within(result).getByText("GLOBAL-SIM")).toBeTruthy();
  });

  it("marks a bad Forex setting at its field and sends nothing", async () => {
    await forex();
    fireEvent.change(screen.getByLabelText("From (UTC date)"), { target: { value: "2026-11-02" } });
    fireEvent.change(screen.getByLabelText("To (UTC date)"), { target: { value: "2026-11-20" } });
    fireEvent.change(screen.getByLabelText("Leverage"), { target: { value: "900" } });
    choose("risk.stop_loss.value");
    fireEvent.change(screen.getByLabelText("Try these values"), { target: { value: "1" } });
    await waitFor(() => expect(runButton().disabled).toBe(false));
    fireEvent.click(runButton());
    expect(await screen.findByText("Leverage must be between 1 and 500.")).toBeTruthy();
    expect(sw.createSweep).not.toHaveBeenCalled();
  });

  it("says when there are no pairs and keeps Run off", async () => {
    vi.mocked(fxApi.listFxPairs).mockResolvedValue({ badge: "GLOBAL-SIM", data_sources: [], items: [] } as never);
    await openSweep();
    fireEvent.change(screen.getByLabelText("Market"), { target: { value: "forex" } });
    expect(await screen.findByText(/No Forex pairs exist yet/)).toBeTruthy();
    expect(runButton().disabled).toBe(true);
  });

  it("shows a Forex backtest-only refusal as sent", async () => {
    vi.mocked(sw.createSweep).mockRejectedValue(new ApiError(422, "BACKTEST_ONLY_FEATURE", "this strategy uses partial exits, which run in the Indian backtest only; the Forex simulator does not support them yet (docs/28)", { features: ["partial exits"] }));
    await forex();
    fireEvent.change(screen.getByLabelText("From (UTC date)"), { target: { value: "2026-11-02" } });
    fireEvent.change(screen.getByLabelText("To (UTC date)"), { target: { value: "2026-11-20" } });
    choose("risk.stop_loss.value");
    fireEvent.change(screen.getByLabelText("Try these values"), { target: { value: "1" } });
    await waitFor(() => expect(runButton().disabled).toBe(false));
    fireEvent.click(runButton());
    expect(await screen.findByText(/^Backtest only: this strategy uses partial exits/)).toBeTruthy();
  });
});

