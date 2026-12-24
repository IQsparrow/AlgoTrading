// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Heatmap, HeatTile } from "../api/market";
import { WATCHLIST_KEY, WATCHLIST_VERSION } from "../lib/watchlistStore";
import { MarketHeatmap } from "./MarketHeatmap";

const api = vi.hoisted(() => ({
  getHeatmap: vi.fn(),
  getInstrument: vi.fn(),
  importMarketSnapshot: vi.fn(),
}));
vi.mock("../api/market", () => api);

const tile = (symbol: string, pct: string, over: Partial<HeatTile> = {}): HeatTile => ({
  symbol, name: `${symbol} Ltd`, instrument_id: `id-${symbol}`, series: "EQ", price: "1300.00", prev_close: "1250.00", change: "50.00",
  change_pct: pct, volume: 1000, turnover: "90000000.00", live: false, ...over,
});

const DATA: Heatmap = {
  trade_date: "2026-12-24", universe: "fno", count: 3, live: 0, breadth: { advances: 1, declines: 1, unchanged: 1 },
  tiles: [tile("RELIANCE", "4.00"), tile("TCS", "-2.50", { turnover: "80000000.00" }), tile("NOINST", "0.00", { instrument_id: null, turnover: "70000000.00" })],
  movers: { gainers: [tile("RELIANCE", "4.00")], losers: [tile("TCS", "-2.50")], active: [tile("RELIANCE", "4.00")] },
};
const EMPTY: Heatmap = { trade_date: null, universe: "fno", count: 0, live: 0, breadth: null, tiles: [], movers: { gainers: [], losers: [], active: [] } };
const flush = () => act(async () => { await Promise.resolve(); await Promise.resolve(); });

beforeEach(() => {
  vi.stubGlobal("ResizeObserver", class { observe() { return; } disconnect() { return; } });
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(900);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(500);
  api.getHeatmap.mockReset().mockResolvedValue(DATA);
  api.getInstrument.mockReset().mockImplementation((id: string) => Promise.resolve({ id, symbol: id.replace("id-", "") }));
  api.importMarketSnapshot.mockReset();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  window.localStorage.clear();
});

describe("Market heatmap", () => {
  it("shows the date, the breadth and one coloured tile per stock, sized inside the box", async () => {
    render(<MarketHeatmap role="member" onOpenChart={vi.fn()} />);
    await flush();
    expect(api.getHeatmap).toHaveBeenCalledWith("fno", [], 250, expect.anything());
    const summary = screen.getByText("24 Dec 2026").parentElement as HTMLElement;
    expect(summary.textContent).toContain("3 stocks");
    expect(summary.textContent).toContain("▲ 1 up");
    expect(summary.textContent).toContain("▼ 1 down");
    expect(summary.textContent).toContain("End of day");
    const box = screen.getByRole("group", { name: "Stocks by turnover and change" });
    const up = within(box).getByRole("button", { name: "RELIANCE +4.00%, 1,300.00" });
    expect(up.className).toContain("heat-up-4");
    expect(within(box).getByRole("button", { name: /^TCS −2\.50%/ }).className).toContain("heat-down-3");
    expect(parseFloat(up.style.width) * parseFloat(up.style.height)).toBeGreaterThan(0);
    expect(screen.queryByText("Import the NSE end-of-day file")).toBeNull(); // not the owner
  });

  it("opens a stock on the chart from a tile or a mover, and not one we hold no instrument for", async () => {
    const open = vi.fn();
    render(<MarketHeatmap role="member" onOpenChart={open} />);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: /^RELIANCE \+4\.00%/ }));
    await flush();
    expect(open).toHaveBeenCalledWith({ id: "id-RELIANCE", symbol: "RELIANCE" });
    fireEvent.click(within(screen.getByRole("region", { name: "Top losers" })).getByRole("button", { name: "TCS" }));
    await flush();
    expect(open).toHaveBeenLastCalledWith({ id: "id-TCS", symbol: "TCS" });
    fireEvent.click(screen.getByRole("button", { name: /^NOINST/ }));
    await flush();
    expect(open).toHaveBeenCalledTimes(2);
  });

  it("asks again when the stock list changes, with the watchlist's NSE stocks", async () => {
    window.localStorage.setItem(WATCHLIST_KEY, JSON.stringify({ version: WATCHLIST_VERSION, lists: [{ id: "w1", name: "Swing", items: [
      { id: "1", symbol: "INFY", exchange: "NSE", segment: "EQ", name: "Infosys" },
      { id: "2", symbol: "NIFTY 50", exchange: "NSE", segment: "IDX", name: "Nifty 50" },
    ] }], activeId: "w1", seeded: true }));
    render(<MarketHeatmap role="member" onOpenChart={vi.fn()} />);
    await flush();
    fireEvent.change(screen.getByLabelText("Stocks"), { target: { value: "symbols" } });
    await flush();
    expect(api.getHeatmap).toHaveBeenLastCalledWith("symbols", ["INFY"], 250, expect.anything());
  });

  it("lets the owner import the NSE file and says what happened, or why it was refused", async () => {
    api.getHeatmap.mockResolvedValue(EMPTY);
    api.importMarketSnapshot.mockResolvedValueOnce({ trade_date: "2026-12-24", rows: 2100, matched: 1980, skipped: {} });
    render(<MarketHeatmap role="owner" onOpenChart={vi.fn()} />);
    await flush();
    expect(screen.getByRole("status").textContent).toContain("No end-of-day file is imported yet");
    const pick = screen.getByLabelText("NSE end-of-day file");
    const button = screen.getByRole("button", { name: "Import" }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    const file = new File(["x"], "BhavCopy_NSE_CM.csv.zip", { type: "application/zip" });
    fireEvent.change(pick, { target: { files: [file] } });
    api.getHeatmap.mockResolvedValue(DATA);
    fireEvent.click(button);
    await flush();
    expect(api.importMarketSnapshot).toHaveBeenCalledWith(file);
    expect(screen.getByText(/Imported 24 Dec 2026: 2,100 stocks, 1,980 matched/)).toBeTruthy();
    expect(screen.getByRole("group", { name: "Stocks by turnover and change" })).toBeTruthy();

    api.importMarketSnapshot.mockRejectedValueOnce(new Error("unknown NSE CM bhavcopy layout"));
    fireEvent.change(screen.getByLabelText("NSE end-of-day file"), { target: { files: [file] } });
    fireEvent.click(screen.getByRole("button", { name: "Import" }));
    await flush();
    expect(screen.getByRole("alert").textContent).toContain("Import refused: unknown NSE CM bhavcopy layout");
  });

  it("shows only the largest stocks when the box is small, and says so", async () => {
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(200);
    vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(130); // room for 20 tiles
    const many = Array.from({ length: 30 }, (_, i) => tile(`S${i}`, "1.00", { turnover: String(1000 - i) }));
    api.getHeatmap.mockResolvedValue({ ...DATA, count: 30, tiles: many });
    render(<MarketHeatmap role="member" onOpenChart={vi.fn()} />);
    await flush();
    const box = screen.getByRole("group", { name: "Stocks by turnover and change" });
    expect(within(box).getAllByRole("button")).toHaveLength(20);
    expect(within(box).queryByRole("button", { name: /^S29 / })).toBeNull();
    expect(screen.getByText("Showing the 20 largest by turnover of 30. The lists below cover them all.")).toBeTruthy();
  });

  it("says when the heatmap could not be read", async () => {
    api.getHeatmap.mockRejectedValue(new Error("server down"));
    render(<MarketHeatmap role="member" onOpenChart={vi.fn()} />);
    await flush();
    expect(screen.getByRole("alert").textContent).toContain("Could not load the heatmap: server down");
  });
});
