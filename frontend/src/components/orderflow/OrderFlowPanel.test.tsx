// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../../api/orderflowFeed";
import type { OrderFlowFeed } from "../../api/orderflowFeed";
import * as recordings from "../../api/orderflowRecording";
import { OrderFlowPanel } from "./OrderFlowPanel";

vi.mock("../../api/orderflowFeed", async (original) => ({ ...(await original<typeof import("../../api/orderflowFeed")>()), getOrderFlowFeed: vi.fn(), getOrderFlowInstruments: vi.fn(), getDelta: vi.fn(), getLargeTrades: vi.fn(), startOrderFlowFeed: vi.fn(), stopOrderFlowFeed: vi.fn() }));
vi.mock("../../api/orderflowRecording", () => ({ getDataHealth: vi.fn(), getRecordings: vi.fn() }));

const stopped: OrderFlowFeed = {
  enabled: true, running: false, source: null, status: "STOPPED", usable: false, reason: "", instrument: null, available: [], book: null, flow: null, quality: [], health: null,
  sources: [{ id: "binance", label: "Binance", simulated: false }, { id: "mock", label: "Mock gold", simulated: true }],
};
const live: OrderFlowFeed = {
  ...stopped, running: true, source: "binance", status: "VALID", usable: true, available: ["XAUUSDT"],
  instrument: { instrument_id: "binance_usdm:XAUUSDT", venue: "binance_usdm", symbol: "XAUUSDT", instrument_type: "PERPETUAL", base_asset: "XAU", quote_asset: "USDT", tick_size: "0.01", step_size: "0.001", data_source: "binance_usdm", simulated: false },
  book: {
    best_bid: "3643.49", best_ask: "3643.50", spread: "0.01", mid: "3643.495", levels_held: { bids: 1000, asks: 1000 }, known_from: "3630.00", known_to: "3655.10",
    bids: [{ price: "3643.49", qty: "80.180", cumulative: "80.180" }], asks: [{ price: "3643.50", qty: "22.923", cumulative: "22.923" }],
  },
  flow: {
    since: "2026-12-25T13:57:00.600+00:00", buy: "29.667", sell: "0.505", cvd: "29.162", delta_percent: "96.7", trades: 28, complete: true, missing_trades: 0, interruptions: 0, duplicates: 0,
    bars: [{ time: "2026-12-25T13:57:00.000+00:00", open: "3643.40", high: "3643.60", low: "3643.40", close: "3643.50", volume: "2.505", complete: true, forming: true, cvd_complete: true, buy: "0.505", sell: "2.000", delta: "-1.495", delta_percent: "-59.7", cvd: "29.162", trades: 28 }],
    recent: [{ trade_id: 1, time: "2026-12-25T13:57:05.000+00:00", price: "3643.50", qty: "0.005", side: "BUY", source_event: "aggTrade" }],
  },
  health: { started_at: "", last_event_at: null, last_event_age_ms: 40, latency_ms_p50: 145, latency_ms_p95: 300, messages: 1, updates_applied: 258, updates_ignored: 0, sequence_gaps: 2, crossed_books: 0, snapshots: 1, reconnects: 1, invalid_messages: 0, book_checks: 4, book_mismatches: 1, last_check_at: null, quality_events: 1, recording: false },
};

afterEach(cleanup);
const contract = (symbol: string, base_asset: string) => ({ ...live.instrument!, symbol, base_asset, running: false });

beforeEach(() => {
  vi.mocked(api.getOrderFlowInstruments).mockReset().mockResolvedValue([
    { id: "binance", label: "Binance", simulated: false, error: "", instruments: [contract("XAUUSDT", "XAU"), contract("PAXGUSDT", "PAXG")] },
    { id: "mock", label: "Mock gold", simulated: true, error: "", instruments: [contract("XAUUSDT-MOCK", "XAU")] },
  ]);
  vi.mocked(api.getOrderFlowFeed).mockReset().mockResolvedValue(stopped);
  vi.mocked(api.startOrderFlowFeed).mockReset().mockResolvedValue(live);
  vi.mocked(api.stopOrderFlowFeed).mockReset().mockResolvedValue(stopped);
});

describe("OrderFlow development feed", () => {
  it("starts the chosen source for the owner and shows the book, delta and health", async () => {
    render(<OrderFlowPanel role="owner" tab="overview" />);
    await screen.findByLabelText("Contract");
    fireEvent.change(screen.getByLabelText("Source"), { target: { value: "mock" } });
    fireEvent.click(screen.getByRole("button", { name: "Start" }));
    expect(await screen.findByText("Valid")).toBeTruthy();
    expect(api.startOrderFlowFeed).toHaveBeenCalledWith("mock", "XAUUSDT-MOCK");
    expect(screen.getByText("REAL")).toBeTruthy();
    expect(within(screen.getByRole("region", { name: "Best bid" })).getByText("3,643.49")).toBeTruthy();
    expect(within(screen.getByRole("region", { name: "CVD" })).getByText("+29.162")).toBeTruthy();
    expect(screen.getAllByText("−1.495").length).toBeGreaterThan(0);
    expect(screen.getByText("2 / 1")).toBeTruthy();
    expect(screen.getByText("Off, nothing is stored")).toBeTruthy();
    expect(screen.getByText("4 times, 1 corrected")).toBeTruthy();
    expect(screen.getByText(/Known from 3,630.00 to 3,655.10; prices outside are unknown/)).toBeTruthy();
  });

  it("keeps the recordings open while the feed is stopped", async () => {
    vi.mocked(recordings.getDataHealth).mockReturnValue(new Promise(() => undefined));
    vi.mocked(recordings.getRecordings).mockReturnValue(new Promise(() => undefined));
    render(<OrderFlowPanel role="owner" tab="health" />);
    expect(await screen.findByText("Loading the recordings…")).toBeTruthy();
    expect(screen.queryByText(/The feed is stopped/)).toBeNull();
  });

  it("starts the contract the owner picks", async () => {
    render(<OrderFlowPanel role="owner" tab="overview" />);
    fireEvent.change(await screen.findByLabelText("Contract"), { target: { value: "PAXGUSDT" } });
    fireEvent.click(screen.getByRole("button", { name: "Start" }));
    await screen.findByText("Valid");
    expect(api.startOrderFlowFeed).toHaveBeenCalledWith("binance", "PAXGUSDT");
  });

  it("can still start when the contract list cannot be read", async () => {
    vi.mocked(api.getOrderFlowInstruments).mockResolvedValue([{ id: "binance", label: "Binance", simulated: false, error: "Binance answered HTTP 500", instruments: [] }]);
    render(<OrderFlowPanel role="owner" tab="overview" />);
    expect(await screen.findByText(/The contract list could not be read: Binance answered HTTP 500/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Start" }));
    await screen.findByText("Valid");
    expect(api.startOrderFlowFeed).toHaveBeenCalledWith("binance", null);
  });

  it("asks for the contract list again after a failed request", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      vi.mocked(api.getOrderFlowInstruments).mockRejectedValueOnce(new Error("offline"));
      render(<OrderFlowPanel role="owner" tab="overview" />);
      await screen.findByRole("button", { name: "Start" });
      expect(screen.queryByLabelText("Contract")).toBeNull();
      await act(async () => { await vi.advanceTimersByTimeAsync(5100); });
      expect(await screen.findByLabelText("Contract")).toBeTruthy();
    } finally {
      vi.useRealTimers();
    }
  });

  it("lists the faults with their state", async () => {
    const event = { number: 1, kind: "gap", detail: "an event is missing from the stream", state: "repaired" as const, started_at: "2026-12-25T14:00:00.000+00:00", ended_at: "2026-12-25T14:00:02.400+00:00", seconds: 2.4, from_id: 5, to_id: 9, repeats: 0 };
    vi.mocked(api.getOrderFlowFeed).mockResolvedValue({ ...live, quality: [{ ...event, number: 2, kind: "trades_missing", state: "lost", detail: "3 trades never arrived" }, event] });
    render(<OrderFlowPanel role="owner" tab="overview" />);
    const table = await screen.findByRole("region", { name: "Faults of the feed" });
    expect(within(table).getByText("Lost update")).toBeTruthy();
    expect(within(table).getByText("Repaired")).toBeTruthy();
    expect(within(table).getByText("3 trades never arrived")).toBeTruthy();
    expect(within(table).getByText("Lost")).toBeTruthy();
  });

  it("shows no prices while the book is not proven, says why, and marks the CVD incomplete", async () => {
    vi.mocked(api.getOrderFlowFeed).mockResolvedValue({ ...live, status: "GAP_DETECTED", usable: false, book: null, reason: "an event is missing from the stream", flow: { ...live.flow!, complete: false, missing_trades: 3, interruptions: 1 } });
    render(<OrderFlowPanel role="owner" tab="overview" />);
    expect(await screen.findByText("Gap found")).toBeTruthy();
    expect(screen.getByText("an event is missing from the stream")).toBeTruthy();
    expect(screen.queryByText("3,643.49")).toBeNull();
    expect(screen.getByText(/3 trades never arrived since the start. Delta and CVD over that time are incomplete/)).toBeTruthy();
  });

  it("labels simulated data", async () => {
    vi.mocked(api.getOrderFlowFeed).mockResolvedValue({ ...live, source: "mock", instrument: { ...live.instrument!, simulated: true } });
    render(<OrderFlowPanel role="owner" tab="overview" />);
    expect(await screen.findByText("SYNTHETIC")).toBeTruthy();
    expect(screen.queryByText("REAL")).toBeNull();
  });

  it("lets a member read but not start", async () => {
    render(<OrderFlowPanel role="member" tab="overview" />);
    expect(await screen.findByText("The feed is stopped. The owner starts it here.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Start" })).toBeNull();
  });

  it("removes old prices when the server stops answering", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      vi.mocked(api.getOrderFlowFeed).mockResolvedValueOnce(live).mockRejectedValue(new Error("offline"));
      render(<OrderFlowPanel role="owner" tab="overview" />);
      expect(await screen.findByText("Valid")).toBeTruthy();
      await act(async () => { await vi.advanceTimersByTimeAsync(1100); });
      expect(screen.getByRole("alert").textContent).toContain("Could not read the feed");
      expect(screen.queryByText("3,643.49")).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });
});
