// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import { listBacktests } from "../api/backtests";
import { getInstrument } from "../api/market";
import { listStrategies, listVersions } from "../api/strategies";
import type { BacktestRun } from "../api/types";
import { CompareRuns } from "./CompareRuns";

vi.mock("../api/backtests", () => ({ listBacktests: vi.fn() }));
vi.mock("../api/market", () => ({ getInstrument: vi.fn() }));
vi.mock("../api/strategies", () => ({ listStrategies: vi.fn(), listVersions: vi.fn() }));

const run = (id: string, over: Record<string, unknown> = {}, metrics: Record<string, string | number> = {}): BacktestRun => ({
  id, strategy_version_id: "v1", instrument_id: "i1", timeframe: "15m", from_ts: "2026-01-01T00:00:00+00:00", to_ts: "2026-02-01T00:00:00+00:00",
  status: "SUCCEEDED", cost_model: { model_id: "m", rates_as_of: "2026-01-01", rates_status: "OK" }, config: { initial_capital: "100000", slippage_bps: "5" },
  data_snapshot: { bars_in_range: 100, candles_sha256: "abc" }, result_sha256: `hash-${id}`, premium_source: null, created_at: "2026-02-02T00:00:00+00:00", finished_at: "",
  metrics: { net_pnl: "100", net_return: "0.05", max_drawdown: "0.02", total_costs: "5", number_of_trades: 4, ...metrics }, costs_itemized: {}, ...over,
} as unknown as BacktestRun);

const runs = [run("a"), run("b", { timeframe: "5m" }, { net_pnl: "250.50", max_drawdown: "0.01" }), run("c", { strategy_version_id: "v2" })];

beforeEach(() => {
  vi.mocked(listBacktests).mockResolvedValue(runs);
  vi.mocked(getInstrument).mockResolvedValue({ id: "i1", symbol: "NIFTY 50" } as never);
  vi.mocked(listStrategies).mockResolvedValue([{ id: "s1", name: "Momentum", description: "", created_at: "" }]);
  vi.mocked(listVersions).mockResolvedValue([{ id: "v1", version_int: 1 }, { id: "v2", version_int: 2 }] as never);
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const boxes = () => screen.getAllByRole("checkbox") as HTMLInputElement[];

describe("CompareRuns", () => {
  it("lists runs with the strategy and instrument names", async () => {
    render(<CompareRuns />);
    await waitFor(() => expect(boxes()).toHaveLength(3));
    await waitFor(() => expect(screen.getAllByText("Momentum v1").length).toBe(2));
    expect(screen.getAllByText(/NIFTY 50/).length).toBe(3);
  });

  it("shows an empty state with no runs", async () => {
    vi.mocked(listBacktests).mockResolvedValue([]);
    render(<CompareRuns />);
    expect(await screen.findByText(/No backtest runs yet/)).toBeTruthy();
  });

  it("shows the error and retries", async () => {
    vi.mocked(listBacktests).mockRejectedValueOnce(new ApiError(500, "X", "Server broke", {}));
    render(<CompareRuns />);
    expect(await screen.findByText("Server broke")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(boxes()).toHaveLength(3));
  });

  it("asks for a second run, then compares with exact differences and flags the set-up change", async () => {
    render(<CompareRuns />);
    await waitFor(() => expect(boxes()).toHaveLength(3));
    fireEvent.click(boxes()[0]);
    expect(screen.getByText("Choose one more run to compare.")).toBeTruthy();
    expect(screen.queryByRole("region", { name: "Metric comparison" })).toBeNull();
    fireEvent.click(boxes()[1]);
    const metrics = within(await screen.findByRole("region", { name: "Metric comparison" }));
    const pnl = metrics.getByText("Net P&L").closest("tr")!;
    expect(pnl.textContent).toContain("250.50");
    expect(pnl.textContent).toContain("+150.50");
    expect(pnl.textContent).toContain("best");
    expect(screen.getByText("Set-up differs in: Timeframe. Read the results with that in mind.")).toBeTruthy();
    const setup = within(screen.getByRole("region", { name: "Set-up comparison" }));
    expect(setup.getByText("Timeframe").closest("tr")!.className).toContain("compare-differs");
    expect(setup.getByText("hash-a")).toBeTruthy();
  });

  it("says so when the set-up is identical", async () => {
    vi.mocked(listBacktests).mockResolvedValue([run("a"), run("b")]);
    render(<CompareRuns />);
    await waitFor(() => expect(boxes()).toHaveLength(2));
    boxes().forEach((box) => fireEvent.click(box));
    expect(await screen.findByText(/same set-up/)).toBeTruthy();
  });

  it("allows at most three runs", async () => {
    vi.mocked(listBacktests).mockResolvedValue([run("a"), run("b"), run("c"), run("d")]);
    render(<CompareRuns />);
    await waitFor(() => expect(boxes()).toHaveLength(4));
    [0, 1, 2].forEach((i) => fireEvent.click(boxes()[i]));
    expect(boxes()[3].disabled).toBe(true);
    expect(screen.getByText(/3 of 3 chosen/)).toBeTruthy();
    fireEvent.click(boxes()[0]);
    expect(boxes()[3].disabled).toBe(false);
  });

  it("falls back to short ids when names cannot be loaded, and renders names as plain text", async () => {
    vi.mocked(getInstrument).mockRejectedValue(new Error("nope"));
    vi.mocked(listStrategies).mockResolvedValue([{ id: "s1", name: "<img src=x onerror=alert(1)>", description: "", created_at: "" }]);
    const { container } = render(<CompareRuns />);
    await waitFor(() => expect(boxes()).toHaveLength(3));
    await waitFor(() => expect(screen.getAllByText(/<img src=x/).length).toBeGreaterThan(0));
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getAllByText(/instrument i1/).length).toBe(3);
  });
});
