// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getAiUsage, type AiUsage } from "../../api/ai";
import { ApiError } from "../../api/client";
import type { FeedInstrument } from "../../api/orderflowFeed";
import { deleteRun, getRun, getRunTrade, getRuns, reviewRun, startRun, stopRun, type PaperRun, type PaperTrade, type RunDetail, type RunList } from "../../api/orderflowPaper";
import { getReplayDays, type ReplayDay } from "../../api/orderflowReplay";
import { listStrategies, listVersions } from "../../api/strategies";
import type { StrategyVersion } from "../../api/types";
import { PaperTab } from "./PaperTab";
import type { FlowPick } from "./StrategyTab";
import { lasted } from "./text";

vi.mock("../../api/orderflowPaper", () => ({ deleteRun: vi.fn(), getRun: vi.fn(), getRunTrade: vi.fn(), getRuns: vi.fn(), reviewRun: vi.fn(), startRun: vi.fn(), stopRun: vi.fn() }));
vi.mock("../../api/orderflowReplay", () => ({ getReplayDays: vi.fn() }));
vi.mock("../../api/strategies", () => ({ listStrategies: vi.fn(), listVersions: vi.fn() }));
vi.mock("../../api/ai", () => ({ getAiUsage: vi.fn() }));

const gold = { instrument_id: "binance_usdm:XAUUSDT", symbol: "XAUUSDT", base_asset: "XAU", quote_asset: "USDT", simulated: false } as FeedInstrument;
const defaults = { capital: "10000", fee_percent: "0.05", slippage_ticks: 1, latency_ms: 250, funding_percent: "0.01", leverage: 1, max_qty: "10", max_trade_loss: null, max_daily_loss: "300" };
const run = (more: Partial<PaperRun> = {}): PaperRun => ({
  id: "r1", kind: "backtest", status: "ended", message: "", strategy: { version_id: "v2", version: 2, name: "Flow" }, instrument: gold, settings: defaults,
  from: "2026-12-25T10:00:00.000+00:00", to: "2026-12-25T12:00:00.000+00:00", done: "2026-12-25T12:00:00.000+00:00", created_at: "", ended_at: "2026-12-25T12:01:00.000+00:00", trades: 1, net: "-5.0409", ...more,
});
const trade: PaperTrade = {
  seq: 1, side: "SHORT", qty: "1.371", signal_at: "2026-12-25T10:13:00.000+00:00", entry_at: "2026-12-25T10:13:01.622+00:00", entry_price: "3646.790", exit_at: "2026-12-25T10:14:01.366+00:00",
  exit_price: "3646.820", exit_reason: "exit rules satisfied", stop: "3647.79", target: "3645.29", unseen_seconds: 90, gross: "-0.0411", fees: "4.9998", funding: "0.0000", net: "-5.0409",
  spread_cost: "0.0137", slippage_cost: "0.0274", worst: "-0.0411", best: "0.0000",
};
const detail = (more: Partial<RunDetail> = {}): RunDetail => ({
  ...run(), report: {
    final_equity: "9994.96", net_pnl: "-5.04", gross_pnl: "-0.04", net_return: "-0.000504", max_drawdown: "0.000504", win_rate: "0.000000", profit_factor: "0.000000", expectancy: "-5.04", avg_win: null, avg_loss: "-5.04",
    won: 0, fees: "4.9998", funding: "0.0000", spread_cost: "0.0137", slippage_cost: "0.0274", held_seconds: 60,
    by_side: [{ side: "SHORT", trades: 1, won: 0, net: "-5.0409" }], by_exit: [{ reason: "exit rules satisfied", trades: 1, won: 0, net: "-5.0409" }],
  },
  trade_list: [trade], notes: [{ at: "2026-12-25T10:20:00.000+00:00", rule: "MAX_DAILY_LOSS", detail: "entry refused: 300.00 lost today" }],
  result: { fingerprint: "ab", unrecorded_seconds: 65, gaps: [["2026-12-25T10:30:00.000+00:00", "2026-12-25T10:31:05.000+00:00"]], gaps_more: 0 }, live: null, ...more,
});
const list = (...runs: PaperRun[]): RunList => ({ runs, defaults, funding_hours: 4, max_days: 14 });
const day = (date: string, from: string, to: string) => ({ day: date, instrument_id: gold.instrument_id, symbol: "XAUUSDT", simulated: false, from: `${from}:00.000+00:00`, to: `${to}:00.000+00:00`, recorded: [] }) as unknown as ReplayDay;
const days = [day("2026-12-26", "2026-12-25T18:30", "2026-12-25T19:00"), day("2026-12-25", "2026-12-25T10:00", "2026-12-25T18:29")];

function Tab({ start = { strategyId: "s1", versionId: "v2" }, instrument = gold, ...rest }: { start?: FlowPick | null; instrument?: FeedInstrument | null; onReplay?: (id: string, at: string) => void; onOpenAiSettings?: () => void }) {
  const [pick, setPick] = useState<FlowPick | null>(start);
  return <PaperTab instrument={instrument} pick={pick} onPick={setPick} {...rest} />;
}
const button = (name: string | RegExp) => screen.getByRole("button", { name }) as HTMLButtonElement;

beforeEach(() => {
  vi.mocked(getRuns).mockReset().mockResolvedValue(list(run()));
  vi.mocked(getRun).mockReset().mockResolvedValue(detail());
  vi.mocked(getRunTrade).mockReset().mockResolvedValue({
    ...trade, entry_features: [{ id: "delta", group: "", label: "Delta of the last bar", value: "-4.2 ounces", why: "" }, { id: "book_10", group: "", label: "Order book", value: null, why: "no proven book" }],
    exit_features: [{ id: "delta", group: "", label: "Delta of the last bar", value: "1.5 ounces", why: "" }],
  });
  vi.mocked(startRun).mockReset().mockResolvedValue(detail({ id: "r2" }));
  vi.mocked(stopRun).mockReset().mockResolvedValue(detail({ kind: "paper", status: "ended" }));
  vi.mocked(deleteRun).mockReset().mockResolvedValue({ deleted: true });
  vi.mocked(reviewRun).mockReset();
  vi.mocked(getReplayDays).mockReset().mockResolvedValue(days);
  vi.mocked(getAiUsage).mockReset().mockResolvedValue({ configured: true } as AiUsage);
  vi.mocked(listStrategies).mockReset().mockResolvedValue([{ id: "s1", name: "Flow", description: "", created_at: "" }]);
  vi.mocked(listVersions).mockReset().mockResolvedValue([{ id: "v1", version_int: 1 }, { id: "v2", version_int: 2 }] as StrategyVersion[]);
});
afterEach(cleanup);

describe("Paper trading", () => {
  it("starts a paper run on the live feed with the typed costs, and an empty limit as none", async () => {
    render(<Tab start={null} />);
    const choose = await screen.findByLabelText("Strategy");
    await waitFor(() => expect((choose as HTMLSelectElement).disabled).toBe(false));
    expect(button("Start paper trading").disabled).toBe(true);
    fireEvent.change(choose, { target: { value: "s1" } });
    await waitFor(() => expect(button("Start paper trading").disabled).toBe(false));
    fireEvent.change(screen.getByLabelText("Capital (USDT)"), { target: { value: "2500" } });
    fireEvent.change(screen.getByLabelText("Slippage (ticks)"), { target: { value: "3" } });
    fireEvent.change(screen.getByLabelText("Stop for the day at a loss of (USDT)"), { target: { value: " " } });
    fireEvent.click(button("Start paper trading"));
    await waitFor(() => expect(startRun).toHaveBeenCalledWith({
      kind: "paper", instrument_id: gold.instrument_id, version_id: "v2", settings: { ...defaults, capital: "2500", slippage_ticks: 3, max_daily_loss: null },
    }));
  });

  it("offers one recorded day or all of them, also while the feed is stopped", async () => {
    render(<Tab instrument={null} />);
    await screen.findByRole("option", { name: "Backtest: all 2 recorded days, XAUUSDT" });
    expect(screen.getByText(/The live feed is stopped/)).toBeTruthy();
    await waitFor(() => expect(button("Run the backtest").disabled).toBe(false));
    fireEvent.click(button("Run the backtest"));
    await waitFor(() => expect(startRun).toHaveBeenCalledWith(expect.objectContaining({ kind: "backtest", from: days[1].from, to: days[0].to })));
    await waitFor(() => expect(button("Run the backtest").disabled).toBe(false));
    fireEvent.change(screen.getByLabelText("Trade on"), { target: { value: `2026-12-25 ${gold.instrument_id}` } });
    fireEvent.click(button("Run the backtest"));
    await waitFor(() => expect(startRun).toHaveBeenLastCalledWith(expect.objectContaining({ from: days[1].from, to: days[1].to })));
  });

  it("says why a run could not start", async () => {
    vi.mocked(startRun).mockRejectedValue(new ApiError(422, "VALIDATION_ERROR", "a backtest is running; wait for it or stop it first"));
    render(<Tab />);
    await waitFor(() => expect(button("Start paper trading").disabled).toBe(false));
    fireEvent.click(button("Start paper trading"));
    expect(await screen.findByText(/a backtest is running/)).toBeTruthy();
  });

  it("shows the report, what was not recorded and what was refused", async () => {
    render(<Tab />);
    const shown = within(await screen.findByRole("region", { name: "Run" }));
    expect(shown.getByRole("heading", { name: "Flow v2" })).toBeTruthy();
    expect(within(shown.getByRole("region", { name: "Net result" })).getByText("−5.04")).toBeTruthy();
    expect(shown.getByText("USDT, −0.05 % of the capital")).toBeTruthy();
    expect(within(shown.getByRole("region", { name: "Costs taken off" })).getByText("−5.00")).toBeTruthy();
    expect(shown.getByText(/^1 min of this time were not recorded: 16:00:00 to 16:01:05/)).toBeTruthy();
    expect(shown.getByText(/So few trades say little/)).toBeTruthy();
    expect(within(screen.getByRole("table", { name: "Refused entries" })).getByText(/300.00 lost today/)).toBeTruthy();
    expect(shown.queryByRole("button", { name: "Stop" })).toBeNull();
  });

  it("shows what was known at the entry and at the exit, and opens the trade in the replay", async () => {
    const onReplay = vi.fn();
    render(<Tab onReplay={onReplay} />);
    fireEvent.click(await screen.findByRole("button", { name: "Show trade 1" }));
    const figures = within(await screen.findByRole("table", { name: "Figures of trade 1" }));
    const cells = figures.getAllByRole("row").slice(1).map((r) => [...r.querySelectorAll("td")].map((c) => c.textContent));
    expect(cells).toEqual([["Delta of the last bar", "-4.2 ounces", "1.5 ounces"], ["Order book", "Not known: no proven book", "–"]]);
    expect(screen.getByText(/For 2 min of it the order book was not seen/)).toBeTruthy();
    fireEvent.click(button("Open in replay"));
    expect(onReplay).toHaveBeenCalledWith(gold.instrument_id, trade.entry_at);
  });

  it("shows an open position, asks before it stops a run, and says when the feed gives no prices", async () => {
    const position = { side: "LONG" as const, qty: "1.000", entry_at: trade.entry_at, entry_price: "3646.790", stop: "3645.79", trailed: false, target: null, price: "3647.00", priced_at: trade.entry_at, result: "0.2100", fee: "1.8", funding: "0" };
    const open = detail({ kind: "paper", status: "running", to: null, result: null, trades: 0, trade_list: [], live: { feed: false, checked: null, cash: "9998.2", position, problem: "" } });
    vi.mocked(getRun).mockResolvedValue(open);
    render(<Tab />);
    const shown = within(await screen.findByRole("group", { name: "Open position" }));
    expect(shown.getByText("+0.21")).toBeTruthy();
    expect(shown.getByText("the strategy has none")).toBeTruthy();
    expect(screen.getByText(/gives no proven prices now/)).toBeTruthy();
    fireEvent.click(button("Stop"));
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.getByText(/closed at the next proven price/)).toBeTruthy();
    expect(stopRun).not.toHaveBeenCalled();
    fireEvent.click(dialog.getByRole("button", { name: "Stop" }));
    await waitFor(() => expect(stopRun).toHaveBeenCalledWith("r1"));
  });

  it("deletes a run only after a yes", async () => {
    render(<Tab />);
    fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.getByText(/deleted for good/)).toBeTruthy();
    vi.mocked(getRuns).mockResolvedValue(list());
    fireEvent.click(dialog.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteRun).toHaveBeenCalledWith("r1"));
    expect(await screen.findByText("No run yet.")).toBeTruthy();
    expect(screen.queryByRole("region", { name: "Run" })).toBeNull();
  });

  it("shows the progress of a backtest and no report before its end", async () => {
    vi.mocked(getRun).mockResolvedValue(detail({ status: "running", done: "2026-12-25T11:00:00.000+00:00", result: null, trades: 0, trade_list: [], notes: [] }));
    render(<Tab />);
    const bar = (await screen.findByRole("progressbar", { name: "Backtest progress" })) as HTMLProgressElement;
    expect(bar.value).toBe(0.5);
    expect(screen.queryByRole("region", { name: "Net result" })).toBeNull();
    fireEvent.click(button("Stop"));
    await waitFor(() => expect(stopRun).toHaveBeenCalledWith("r1"));
  });

  it("asks the AI only on a click, and points to the settings when none is set up", async () => {
    vi.mocked(reviewRun).mockResolvedValue({
      outcome: "shown", problems: [], attempts: 1, data_source: "XAUUSDT perpetual.", facts: [{ id: "net", group: "", label: "Net result", value: "-5.04 USDT", why: "" }], usage: { input_tokens: 1, output_tokens: 1, calls: 1, models: ["m"] },
      answer: { observation: "Fees took the result.", supporting_evidence: [{ text: "It lost 5.04 USDT.", facts: ["net"] }], conflicting_evidence: [], uncertainty: "One trade.", possible_interpretation: "Too short.", research_ideas: [] },
    });
    const { unmount } = render(<Tab />);
    fireEvent.click(await screen.findByRole("button", { name: "Review these trades" }));
    expect(await screen.findByText("Fees took the result.")).toBeTruthy();
    expect(screen.getByText("Net result: -5.04 USDT")).toBeTruthy();
    expect(reviewRun).toHaveBeenCalledTimes(1);
    unmount();
    vi.mocked(getAiUsage).mockResolvedValue({ configured: false } as AiUsage);
    const open = vi.fn();
    render(<Tab onOpenAiSettings={open} />);
    fireEvent.click(await screen.findByRole("button", { name: "Open Settings → AI" }));
    expect(open).toHaveBeenCalled();
    expect(button("Review these trades").disabled).toBe(true);
  });

  it("writes how long something lasted", () => {
    expect([45, 90, 3600, 7500].map(lasted)).toEqual(["45 s", "2 min", "1 h 0 min", "2 h 5 min"]);
  });
});
