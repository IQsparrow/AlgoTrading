// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Toolbar } from "./Toolbar";
import { ReplayBar } from "./ReplayBar";
import { IndicatorBar } from "./IndicatorBar";
import { ChartContextRail } from "./ChartContextRail";
import { Watchlist } from "./Watchlist";
import { apiRequest } from "../api/client";

vi.mock("../api/client", () => ({ apiRequest: vi.fn(), errorMessage: (error: Error) => error.message }));
afterEach(() => { cleanup(); vi.useRealTimers(); vi.clearAllMocks(); });

describe("Chart toolbar", () => {
  it("keeps timeframe, go-to-date and latest callbacks, and source labels", () => {
    const timeframe = vi.fn(); const date = vi.fn(); const latest = vi.fn();
    render(<Toolbar instrument={null} timeframe="1d" mode="history" marketOpen={false}
      source={{ label: "SYNTHETIC", synthetic: true }} onTimeframe={timeframe} onGoToDate={date} onLatest={latest} />);
    fireEvent.click(screen.getByRole("button", { name: "5m" })); expect(timeframe).toHaveBeenCalledWith("5m");
    fireEvent.change(screen.getByLabelText("Go to date (IST)"), { target: { value: "2026-11-27" } });
    fireEvent.click(screen.getByRole("button", { name: "Go to date" })); expect(date).toHaveBeenCalledWith("2026-11-27");
    fireEvent.click(screen.getByRole("button", { name: "Latest" })); expect(latest).toHaveBeenCalledOnce();
    expect(screen.getByText("SYNTHETIC")).toBeTruthy(); expect(screen.getByText("Market closed")).toBeTruthy();
  });
});

describe("Replay controls", () => {
  const actions = { onSpeed: vi.fn(), onStart: vi.fn(), onStep: vi.fn(), onTogglePlay: vi.fn(), onExit: vi.fn() };
  it("keeps start date, stepping, playback, speed and exit actions", () => {
    const props = { ...actions, active: false, busy: false, playing: false, speed: 1 as const, cursorLabel: null };
    const { rerender } = render(<ReplayBar {...props} />);
    expect((screen.getByRole("button", { name: "Start" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Replay start date (IST)"), { target: { value: "2026-11-27" } });
    fireEvent.click(screen.getByRole("button", { name: "Start" })); expect(actions.onStart).toHaveBeenCalledWith("2026-11-27");
    rerender(<ReplayBar {...props} active cursorLabel="27 Nov 09:15" />);
    fireEvent.click(screen.getByLabelText("Step back")); expect(actions.onStep).toHaveBeenCalledWith(-1);
    fireEvent.click(screen.getByLabelText("Step forward")); expect(actions.onStep).toHaveBeenCalledWith(1);
    fireEvent.click(screen.getByLabelText("Play")); expect(actions.onTogglePlay).toHaveBeenCalledOnce();
    fireEvent.change(screen.getByLabelText("Replay speed"), { target: { value: "2" } }); expect(actions.onSpeed).toHaveBeenCalledWith(2);
    fireEvent.click(screen.getByRole("button", { name: "Exit replay" })); expect(actions.onExit).toHaveBeenCalledOnce();
    rerender(<ReplayBar {...props} active busy playing />);
    expect((screen.getByLabelText("Step forward") as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByLabelText("Pause")).toBeTruthy();
  });
});

describe("Indicators and Chart context", () => {
  it("keeps overlay and oscillator callbacks", () => {
    const toggle = vi.fn(); const pane = vi.fn(); const overlayTf = vi.fn();
    render(<IndicatorBar enabled={["EMA20"]} pane={null} chartTimeframe="5m" overlayTf={null}
      onToggle={toggle} onPane={pane} onOverlayTf={overlayTf} />);
    fireEvent.click(screen.getByRole("button", { name: "EMA 20" })); expect(toggle).toHaveBeenCalledWith("EMA20");
    fireEvent.change(screen.getByLabelText("Oscillator pane"), { target: { value: "RSI" } }); expect(pane).toHaveBeenCalledWith("RSI");
    fireEvent.change(screen.getByLabelText("Overlay timeframe"), { target: { value: "15m" } }); expect(overlayTf).toHaveBeenCalledWith("15m");
  });
  it("shows existing signals and truthful Positions and Notes empty states", () => {
    render(<ChartContextRail strategyLabel="EMA crossover v1" signals={[{ ts: "2026-11-27T04:00:00Z", type: "ENTER_LONG", reason: "cross above" }]} />);
    expect(screen.getByText("No deployment selected for this chart.")).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "Signals" }));
    expect(screen.getByText("ENTER LONG")).toBeTruthy(); expect(screen.getByText("09:30:00")).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "Notes" })); expect(screen.getByText("No notes for this instrument.")).toBeTruthy();
  });
  it("shows an empty signal table before selecting a strategy", () => {
    render(<ChartContextRail signals={[]} />); fireEvent.click(screen.getByRole("tab", { name: "Signals" }));
    expect(screen.getByText("Select a strategy to view its signals.")).toBeTruthy();
  });
});

describe("Watchlist states", () => {
  beforeEach(() => {
    window.localStorage.setItem("algo.watchlists.v1", JSON.stringify({ version: 1, seeded: true, activeId: "l1", lists: [{ id: "l1", name: "My watchlist", items: [] }] }));
  });
  afterEach(() => window.localStorage.clear());
  it("keeps search, segment selection and instrument selection", async () => {
    vi.useFakeTimers(); const select = vi.fn();
    const item = { id: "nifty", symbol: "NIFTY 50", name: "Nifty index", segment: "IDX", data_source: "synthetic" };
    vi.mocked(apiRequest).mockResolvedValue([item]);
    render(<Watchlist selectedId="nifty" onSelect={select} />);
    expect(screen.getByLabelText("Loading instruments")).toBeTruthy();
    await act(() => vi.advanceTimersByTimeAsync(0));
    fireEvent.click(screen.getByRole("button", { name: /^NIFTY 50/ })); expect(select).toHaveBeenCalledWith(item);
    fireEvent.change(screen.getByLabelText("Search instruments"), { target: { value: "NIFTY" } });
    await act(() => vi.advanceTimersByTimeAsync(250));
    expect(vi.mocked(apiRequest).mock.calls.some(([path]) => String(path).includes("NIFTY"))).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "OPT" }));
    await act(() => vi.advanceTimersByTimeAsync(250));
    expect(vi.mocked(apiRequest).mock.calls.some(([path]) => String(path).includes("segment=OPT"))).toBe(true);
  });
  it("shows errors with retry and an empty search result", async () => {
    vi.useFakeTimers(); vi.mocked(apiRequest).mockRejectedValueOnce(new Error("Unavailable")).mockResolvedValue([]);
    render(<Watchlist selectedId="nifty" onSelect={vi.fn()} />);
    await act(() => vi.advanceTimersByTimeAsync(0)); expect(screen.getByRole("alert").textContent).toContain("Unavailable");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await act(() => vi.advanceTimersByTimeAsync(0)); expect(screen.getByText("No instruments match this search.")).toBeTruthy();
  });
});