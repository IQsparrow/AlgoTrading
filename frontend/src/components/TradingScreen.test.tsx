// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { apiRequest } from "../api/client";
import type { Instrument } from "../api/types";
import { CHART_LAYOUT_KEY, CHART_LAYOUT_VERSION } from "../lib/chartLayout";
import { TradingScreen } from "./TradingScreen";

vi.mock("../api/client", () => ({ apiRequest: vi.fn(), errorMessage: (e: Error) => e.message, ApiError: class extends Error {} }));
vi.mock("./ChartPanel", () => ({ ChartPanel: () => <div data-testid="chart-canvas" /> }));
vi.mock("./StrategyBar", () => ({ StrategyBar: () => null }));
vi.mock("./IndicatorBar", () => ({ IndicatorBar: ({ onPane }: { onPane: (id: "RSI") => void }) => <button type="button" onClick={() => onPane("RSI")}>RSI pane</button> }));
vi.mock("./ReplayBar", () => ({ ReplayBar: () => null }));
vi.mock("./IngestPanel", () => ({ IngestPanel: () => null }));
vi.mock("./ChartContextRail", () => ({ ChartContextRail: () => null }));
vi.mock("./Watchlist", () => ({
  Watchlist: ({ selectedId, onSelect }: { selectedId: string; onSelect: (i: Instrument) => void }) => (
    <div>
      <span data-testid="watch-selected">{selectedId}</span>
      <button onClick={() => onSelect({ id: "bank", symbol: "BANKNIFTY", exchange: "NSE", segment: "IDX", name: "Bank", lot_size: 1, tick_size: "0.05", active: true })}>Pick BANKNIFTY</button>
    </div>
  ),
}));

const nifty: Instrument = { id: "nifty", symbol: "NIFTY 50", exchange: "NSE", segment: "IDX", name: "Nifty", lot_size: 1, tick_size: "0.05", active: true };

function saveLayout(layout: 1 | 2 | 4, panes: { instrument: Instrument | null; timeframe: string }[], active = 0) {
  window.localStorage.setItem(CHART_LAYOUT_KEY, JSON.stringify({ version: CHART_LAYOUT_VERSION, layout, active, syncCrosshair: false, panes }));
}

function setNarrow(narrow: boolean) {
  window.matchMedia = ((query: string) => ({ matches: narrow, media: query, addEventListener: vi.fn(), removeEventListener: vi.fn() })) as unknown as typeof window.matchMedia;
}

const liveCalls = () => vi.mocked(apiRequest).mock.calls.filter(([path]) => String(path).includes("/live/candles")).map(([path]) => String(path));
const stored = () => JSON.parse(window.localStorage.getItem(CHART_LAYOUT_KEY) ?? "null") as { layout: number; active: number; panes: { instrument: { id: string } | null; timeframe: string }[] };

beforeEach(() => {
  window.localStorage.clear();
  setNarrow(false);
  vi.mocked(apiRequest).mockImplementation(async (path: string) => (String(path).includes("/live/candles") ? { rows: [], market_open: true, data_sources: [], as_of: "2026-11-27T04:00:00Z" } : []));
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.resetAllMocks(); window.localStorage.clear(); });

async function flush() { await act(async () => { await Promise.resolve(); await Promise.resolve(); }); }

describe("Chart layout", () => {
  it("starts with one chart and offers 1, 2 and 4", () => {
    render(<TradingScreen />);
    expect(screen.getAllByTestId("chart-canvas")).toHaveLength(1);
    const picker = screen.getByRole("group", { name: "Chart layout" });
    expect(within(picker).getByRole("button", { name: "1 chart" }).getAttribute("aria-pressed")).toBe("true");
    expect(within(picker).queryByRole("button", { name: "Sync crosshair time" })).toBeNull();
  });

  it("switches to two and four charts, keeps pane settings, saves the layout, and restores it on reload", async () => {
    saveLayout(1, [{ instrument: nifty, timeframe: "5m" }, { instrument: null, timeframe: "1d" }, { instrument: null, timeframe: "15m" }, { instrument: null, timeframe: "60m" }]);
    const { unmount } = render(<TradingScreen />);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "4 charts in a grid" }));
    await flush();
    expect(screen.getAllByTestId("chart-canvas")).toHaveLength(4);
    expect(screen.getByRole("group", { name: "Chart 2" }).textContent).toContain("NIFTY 50"); // a new pane starts on the first pane's instrument
    expect(stored().layout).toBe(4);
    fireEvent.click(screen.getByRole("button", { name: "1 chart" }));
    await flush();
    expect(screen.getAllByTestId("chart-canvas")).toHaveLength(1);
    expect(stored().panes[1]?.instrument?.id).toBe("nifty");
    unmount();
    render(<TradingScreen />);
    fireEvent.click(screen.getByRole("button", { name: "2 charts side by side" }));
    await flush();
    expect(screen.getAllByTestId("chart-canvas")).toHaveLength(2);
    expect(screen.getByRole("group", { name: "Chart 1" }).textContent).toContain("5m");
  });

  it("shows the sync toggle only with several charts and remembers it", async () => {
    saveLayout(2, [{ instrument: nifty, timeframe: "5m" }, { instrument: nifty, timeframe: "15m" }]);
    render(<TradingScreen />);
    const toggle = screen.getByRole("button", { name: "Sync crosshair time" });
    expect(toggle.getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(toggle);
    expect(screen.getByRole("button", { name: "Sync crosshair time" }).getAttribute("aria-pressed")).toBe("true");
    expect((JSON.parse(window.localStorage.getItem(CHART_LAYOUT_KEY) ?? "{}") as { syncCrosshair: boolean }).syncCrosshair).toBe(true);
  });
});

describe("Active pane", () => {
  it("applies a watchlist click only to the active pane, and a click on a pane makes it active", async () => {
    saveLayout(2, [{ instrument: nifty, timeframe: "5m" }, { instrument: nifty, timeframe: "15m" }]);
    render(<TradingScreen />);
    await flush();
    expect(screen.getByTestId("watch-selected").textContent).toBe("nifty");
    fireEvent.click(screen.getByRole("button", { name: "Pick BANKNIFTY" }));
    await flush();
    expect(stored().panes.slice(0, 2).map((p) => p.instrument?.id)).toEqual(["bank", "nifty"]);
    fireEvent.click(within(screen.getByRole("group", { name: "Chart 2" })).getByRole("button"));
    await flush();
    expect(stored().active).toBe(1);
    expect(screen.getByTestId("watch-selected").textContent).toBe("nifty");
    fireEvent.click(screen.getByRole("button", { name: "Pick BANKNIFTY" }));
    await flush();
    expect(stored().panes.slice(0, 2).map((p) => p.instrument?.id)).toEqual(["bank", "bank"]);
  });

  it("changes the timeframe of the active pane only", async () => {
    saveLayout(2, [{ instrument: nifty, timeframe: "5m" }, { instrument: nifty, timeframe: "5m" }], 1);
    render(<TradingScreen />);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "15 minutes" }));
    await flush();
    expect(stored().panes.slice(0, 2).map((p) => p.timeframe)).toEqual(["5m", "15m"]);
  });
});

describe("Live polling", () => {
  it("polls once for two charts on the same instrument and timeframe, and again each interval", async () => {
    vi.useFakeTimers();
    saveLayout(2, [{ instrument: nifty, timeframe: "5m" }, { instrument: nifty, timeframe: "5m" }]);
    render(<TradingScreen />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(liveCalls()).toHaveLength(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    expect(liveCalls()).toHaveLength(2);
  });

  it("polls each distinct instrument and timeframe once", async () => {
    vi.useFakeTimers();
    saveLayout(4, [{ instrument: nifty, timeframe: "5m" }, { instrument: nifty, timeframe: "15m" }, { instrument: nifty, timeframe: "5m" }, { instrument: { ...nifty, id: "bank" }, timeframe: "5m" }]);
    render(<TradingScreen />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    const calls = liveCalls();
    expect(calls).toHaveLength(3);
    expect(new Set(calls).size).toBe(3);
    await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    expect(liveCalls()).toHaveLength(6);
  });

  it("stops polling a series when the layout no longer shows it", async () => {
    vi.useFakeTimers();
    saveLayout(2, [{ instrument: nifty, timeframe: "5m" }, { instrument: { ...nifty, id: "bank" }, timeframe: "5m" }]);
    render(<TradingScreen />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(liveCalls()).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "1 chart" }));
    await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    const after = liveCalls().slice(2);
    expect(after).toHaveLength(1);
    expect(after[0]).toContain("instrument_id=nifty");
  });
});

describe("Narrow screens", () => {
  it("shows one chart with a pane switcher instead of the grid", async () => {
    setNarrow(true);
    saveLayout(4, [{ instrument: nifty, timeframe: "5m" }, { instrument: { ...nifty, id: "bank", symbol: "BANKNIFTY" }, timeframe: "15m" }, { instrument: null, timeframe: "60m" }, { instrument: null, timeframe: "1d" }]);
    render(<TradingScreen />);
    await flush();
    expect(screen.getAllByTestId("chart-canvas")).toHaveLength(1);
    const tabs = screen.getByRole("tablist", { name: "Chart panes" });
    expect(within(tabs).getAllByRole("tab")).toHaveLength(4);
    expect(screen.queryByRole("button", { name: "Sync crosshair time" })).toBeNull();
    fireEvent.click(within(tabs).getByRole("tab", { name: /Chart 2/ }));
    await flush();
    expect(stored().active).toBe(1);
    expect(screen.getAllByTestId("chart-canvas")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Search instruments" }));
    expect(screen.getByTestId("watch-selected").textContent).toBe("bank");
  });

  it("keeps the watchlist in a drawer that opens on request and closes after a pick", async () => {
    setNarrow(true);
    saveLayout(1, [{ instrument: nifty, timeframe: "5m" }]);
    render(<TradingScreen />);
    await flush();
    expect(screen.queryByTestId("watch-selected")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Search instruments" }));
    expect(screen.getByRole("dialog", { name: "Side panel" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Pick BANKNIFTY" }));
    await flush();
    expect(screen.queryByTestId("watch-selected")).toBeNull();
    expect(stored().panes[0]?.instrument?.id).toBe("bank");
  });

  it("opens the drawer first when no instrument is chosen yet", async () => {
    setNarrow(true);
    render(<TradingScreen />);
    await flush();
    expect(screen.getByTestId("watch-selected")).toBeTruthy();
  });

  it("keeps the watchlist beside the chart on a wide screen", async () => {
    saveLayout(1, [{ instrument: nifty, timeframe: "5m" }]);
    render(<TradingScreen />);
    await flush();
    expect(screen.getByTestId("watch-selected").textContent).toBe("nifty");
    expect(screen.queryByRole("dialog", { name: "Side panel" })).toBeNull();
  });

  it("has no switcher when only one chart is chosen", () => {
    setNarrow(true);
    render(<TradingScreen />);
    expect(screen.queryByRole("tablist", { name: "Chart panes" })).toBeNull();
  });
});

describe("Indicators on a live chart", () => {
  const row = (iso: string, close: string): unknown[] => [iso, "100", "110", "90", close, "10", null, []];
  const indicatorCalls = () => vi.mocked(apiRequest).mock.calls.filter(([path]) => String(path).includes("/indicators?")).length;

  it("reads indicators again when a new bar starts, not on each price change inside a bar", async () => {
    vi.useFakeTimers();
    let live = [row("2026-11-27T03:45:00Z", "100")];
    vi.mocked(apiRequest).mockImplementation(async (path: string) => {
      if (String(path).includes("/live/candles")) return { rows: live, market_open: true, data_sources: [], as_of: "2026-11-27T04:00:00Z" };
      if (String(path).includes("/indicators?")) return { name: "RSI", timeframe: "5m", params: {}, series: { value: [] } };
      if (String(path).includes("/candles?")) return [row("2026-11-27T03:40:00Z", "99")];
      return [];
    });
    saveLayout(1, [{ instrument: nifty, timeframe: "5m" }]);
    render(<TradingScreen />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    fireEvent.click(screen.getByText("RSI pane"));
    await act(async () => { await vi.advanceTimersByTimeAsync(3000); }); // history and the first live bar are in
    const first = indicatorCalls();
    expect(first).toBeGreaterThanOrEqual(1);
    for (const close of ["101", "102", "103"]) {
      live = [row("2026-11-27T03:45:00Z", close)];
      await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    }
    expect(indicatorCalls()).toBe(first);
    live = [row("2026-11-27T03:45:00Z", "103"), row("2026-11-27T03:50:00Z", "104")];
    await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    expect(indicatorCalls()).toBe(first + 1);
  });
});
