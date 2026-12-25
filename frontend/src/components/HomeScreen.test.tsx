// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as home from "../api/home";
import * as mt5 from "../api/mt5";
import type { Instrument } from "../api/types";
import { saveWatchlists } from "../lib/watchlistStore";
import { HomeScreen } from "./HomeScreen";
import { lastConnectionKey } from "../lib/mt5Chart";

vi.mock("../api/home", () => ({ getHome: vi.fn() }));
vi.mock("../api/mt5", () => ({ getMt5Watch: vi.fn(), getMt5Quotes: vi.fn() }));
vi.mock("./mt5/useMt5Bots", () => ({
  useMt5Approvals: () => ({
    items: [{ id: "a1", label: "EMA cross", symbol: "EURUSD.m", action: "enter", plan: { side: "sell" }, expires_at: new Date(Date.now() + 40_000).toISOString() }],
    error: "", loaded: true, reload: vi.fn(),
  }),
}));

const INDIA: home.IndiaHome = {
  market: "india", as_of: "2026-12-09T10:00:00+00:00", currency: "INR", accounts: 1, approvals_waiting: 0,
  tiles: { equity: "100250.40", closed_today: "-120.00", open_positions: 1, running: 1 },
  curve: { basis: "closed_trades", points: [{ day: "2026-12-07", value: "100000.00" }, { day: "2026-12-08", value: "100370.40" }, { day: "2026-12-09", value: "100250.40" }] },
  automation: [{ id: "d1", name: "EMA RSI v2", symbol: "NIFTY25DECFUT", where: "Paper 1", mode: "paper-live", status: "running", has_position: true }],
};
const FOREX: home.ForexHome = {
  market: "forex", as_of: "", currency: "USD", connection_id: "c1", connection_label: "Vantage demo", connected: true, is_demo: true, approvals_waiting: 1,
  tiles: { balance: "1029.00", equity: "1040.50", today: "11.50", open_positions: 1, floating: "11.50", running: 1 },
  curve: { basis: "deals", points: [] },
  automation: [{ id: "b1", name: "EMA cross", symbol: "EURUSD.m · M5", where: "Vantage demo", mode: "approval", status: "error", has_position: null }],
};

beforeEach(() => {
  window.localStorage.clear();
  vi.mocked(mt5.getMt5Watch).mockResolvedValue({ symbols: ["EURUSD.m"], max: 50 });
  vi.mocked(mt5.getMt5Quotes).mockResolvedValue({ items: [{ symbol: "EURUSD.m", bid: "1.08012", ask: "1.08020", time_msc: 1, digits: 5, age_ms: 10 }] });
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("Home", () => {
  it("India: one sentence, four tiles, the curve with its basis, deployments and the browser's watch list", async () => {
    vi.mocked(home.getHome).mockResolvedValue(INDIA);
    saveWatchlists(window.localStorage, { lists: [{ id: "w1", name: "My watchlist", items: [{ id: "i1", symbol: "RELIANCE", exchange: "NSE", segment: "EQ", name: "Reliance" } as Instrument] }], activeId: "w1", seeded: true });
    const go = vi.fn();
    render(<HomeScreen market="india" onGo={go} />);
    expect(await screen.findByText("1 deployment running. Nothing is waiting for you.")).toBeTruthy();
    expect(within(screen.getByRole("region", { name: "Paper equity" })).getByText("100,250.40")).toBeTruthy();
    expect(within(screen.getByRole("region", { name: "Closed today" })).getByText(/120\.00/)).toBeTruthy();
    const curve = screen.getByRole("img");
    expect(curve.getAttribute("aria-label")).toBe("Equity from 100,000.00 on 2026-12-07 to 100,250.40 on 2026-12-09; lowest 100,000.00, highest 100,370.40.");
    expect(screen.getByText(/money put in plus the net result of the trades closed/)).toBeTruthy();
    const automation = within(screen.getByRole("region", { name: "Automation" }));
    expect(automation.getByText("EMA RSI v2")).toBeTruthy();
    expect(automation.getByText(/NIFTY25DECFUT · Paper 1 · live paper/)).toBeTruthy();
    expect(screen.getByText("RELIANCE")).toBeTruthy();
    expect(screen.queryByRole("region", { name: "Approvals" })).toBeNull(); // India has no approvals
    fireEvent.click(automation.getByRole("button", { name: "Open" }));
    expect(go).toHaveBeenCalledWith("automation");
  });

  it("Forex: asks for the account picked elsewhere, and falls back when it no longer exists", async () => {
    window.localStorage.setItem(lastConnectionKey("u1"), "gone");
    vi.mocked(home.getHome).mockRejectedValueOnce(new Error("not found")).mockResolvedValue(FOREX);
    render(<HomeScreen market="forex" onGo={vi.fn()} userId="u1" />);
    expect(await screen.findByText(/No bots running/)).toBeTruthy();
    expect(vi.mocked(home.getHome).mock.calls).toEqual([["forex", "gone"], ["forex"]]);
    window.localStorage.clear();
  });

  it("Forex: account tiles, bots with an error, approvals with time left, live watch prices", async () => {
    vi.mocked(home.getHome).mockResolvedValue(FOREX);
    render(<HomeScreen market="forex" onGo={vi.fn()} />);
    expect(await screen.findByText("No bots running, 1 stopped by an error. 1 order waits for your approval.")).toBeTruthy();
    expect(within(screen.getByRole("region", { name: "Balance" })).getByText(/Vantage demo · DEMO, USD/)).toBeTruthy();
    expect(within(screen.getByRole("region", { name: "Automation" })).getByText("Error")).toBeTruthy();
    const approvals = within(screen.getByRole("region", { name: "Approvals" }));
    expect(approvals.getByText("sell EURUSD.m")).toBeTruthy();
    expect(approvals.getByText(/^\d+ s$/)).toBeTruthy();
    expect(approvals.queryByRole("button", { name: /Approve|Reject/ })).toBeNull(); // decided in the bell only
    expect(await screen.findByText("1.08012 / 1.08020")).toBeTruthy();
    expect(screen.getByText("Not enough history to draw a line yet.")).toBeTruthy();
  });

  it("shows why the summary could not be read, with Retry", async () => {
    vi.mocked(home.getHome).mockRejectedValueOnce(new Error("server down")).mockResolvedValue(INDIA);
    render(<HomeScreen market="india" onGo={vi.fn()} />);
    expect(await screen.findByText(/Could not read the summary: server down/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("1 deployment running. Nothing is waiting for you.")).toBeTruthy();
  });
});
