// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import * as api from "../../api/mt5";
import type { Mt5Connection, Mt5TlbReport, Mt5TlbSet } from "../../api/mt5";
import { Mt5TlbReportView } from "./Mt5TlbReportView";

vi.mock("../../api/mt5", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/mt5")>()),
  getMt5TlbReport: vi.fn(), createMt5HistoryRequest: vi.fn(), listMt5Symbols: vi.fn(),
}));

afterEach(() => { cleanup(); vi.resetAllMocks(); });

const connection = { id: "c1", label: "demo" } as Mt5Connection;
const set = (over: Partial<Mt5TlbSet> = {}): Mt5TlbSet => ({
  trades: 2, open_trades: 0, wins: 1, win_rate: "50.0", total_points: "120.0", average_points: "60.0", total_money: "1.20", average_money: "0.60",
  largest_loss_money: "-0.50", largest_loss_points: "-50.0", longest_losing_run: 1, hash: "a".repeat(64),
  rows: [{ side: "long", entry_time: "2026-12-02T10:00:00+00:00", entry: "3601.20", line: "3600.00", difference: "1.20", stop: "3590.00", target: "3622.00", exit_time: "2026-12-02T10:30:00+00:00", exit: "3622.00", reason: "tp", points: "280.0", money: "2.80" }],
  rows_total: 1, ...over,
});
const answer = (over: Partial<Mt5TlbReport> = {}): Mt5TlbReport => ({
  model: "trendline_breaker", symbol: "XAUUSD.m", timeframe: "M1", from: "", to: "",
  params: { swing_length: 5, retest_bars: 20, direction: "both", stop_buffer_ticks: 0, risk_reward: "2", max_bars_in_trade: 0 },
  entry: { target_basis: "fill", max_chase: null }, lots: "0.01", commission_per_lot: "0", bars: 3000, bars_with_warmup: 3500,
  first_bar: "2026-12-01T00:00:00+00:00", last_bar: "2026-12-03T00:00:00+00:00", spread_missing: false, point: "0.01", tick_value: "1", currency: "USD",
  sets: { indicator: set({ trades: 44 }), close: set({ trades: 40 }), limit: set({ trades: 30 }) }, hash: "b".repeat(64), model_hash: "c".repeat(64), ...over,
});

async function pickSymbol() {
  const gold = { name: "XAUUSD.m" } as api.Mt5Symbol;
  vi.mocked(api.listMt5Symbols).mockResolvedValue({ items: [gold], total: 1 });
  fireEvent.change(screen.getByLabelText("Search symbols"), { target: { value: "xau" } });
  fireEvent.click(await screen.findByRole("button", { name: /XAUUSD\.m/ }));
}

describe("Trendline Breaker report screen", () => {
  it("shows the three result sets side by side and says the indicator fill cannot be had live", async () => {
    vi.mocked(api.getMt5TlbReport).mockResolvedValue(answer());
    render(<Mt5TlbReportView connection={connection} onBack={() => undefined} />);
    await pickSymbol();
    fireEvent.change(screen.getByLabelText("Lots"), { target: { value: "0.10" } });
    fireEvent.click(screen.getByRole("button", { name: "Run report" }));
    expect(await screen.findByLabelText("a) Indicator-style")).toBeTruthy();
    expect(screen.getByLabelText("b) Entry at the retest bar's close")).toBeTruthy();
    expect(screen.getByLabelText("c) Limit at the line")).toBeTruthy();
    expect(screen.getAllByText(/cannot be achieved in live trading/).length).toBeGreaterThan(0);
    expect(screen.getByText(/Result \(a\) is what the indicator draws/)).toBeTruthy();
    expect(api.getMt5TlbReport).toHaveBeenCalledWith("c1", expect.objectContaining({
      symbol: "XAUUSD.m", timeframe: "M1", lots: "0.10", commission_per_lot: "0", target_basis: "fill", swing_length: 5, retest_bars: 20, direction: "both", risk_reward: "2",
    }));
    // Money and prices are shown exactly as the server sent them.
    expect(screen.getAllByText("3601.20").length).toBeGreaterThan(0);
  });

  it("refuses a missing symbol or a bad setting before asking the server, and shows the server's refusal", async () => {
    render(<Mt5TlbReportView connection={connection} onBack={() => undefined} />);
    fireEvent.click(screen.getByRole("button", { name: "Run report" }));
    expect(await screen.findByText("Choose a symbol first.")).toBeTruthy();
    await pickSymbol();
    fireEvent.change(screen.getByLabelText("Swing length"), { target: { value: "0" } });
    fireEvent.click(screen.getByRole("button", { name: "Run report" }));
    expect(await screen.findByText(/Swing length must be a whole number/)).toBeTruthy();
    expect(api.getMt5TlbReport).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Swing length"), { target: { value: "5" } });
    vi.mocked(api.getMt5TlbReport).mockRejectedValue(new Error("a report covers at most 150000 bars"));
    fireEvent.click(screen.getByRole("button", { name: "Run report" }));
    expect(await screen.findByText(/at most 150000 bars/)).toBeTruthy();
  });

  it("asks for history on request and says when no bars are stored", async () => {
    vi.mocked(api.createMt5HistoryRequest).mockResolvedValue({} as api.Mt5HistoryRequest);
    vi.mocked(api.getMt5TlbReport).mockResolvedValue(answer({ sets: null, note: "no stored bars in this range; load history first", bars: 0 }));
    render(<Mt5TlbReportView connection={connection} onBack={() => undefined} />);
    await pickSymbol();
    fireEvent.click(screen.getByRole("button", { name: "Run report" }));
    expect(await screen.findByText(/no stored bars in this range/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Load history for this range" }));
    await waitFor(() => expect(api.createMt5HistoryRequest).toHaveBeenCalledWith("c1", expect.objectContaining({ symbol: "XAUUSD.m", timeframe: "M1" })));
    expect(await screen.findByText(/History requested/)).toBeTruthy();
  });
});
