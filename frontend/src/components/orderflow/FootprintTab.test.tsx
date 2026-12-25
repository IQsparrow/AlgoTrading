// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { FeedInstrument } from "../../api/orderflowFeed";
import { openFootprint, type FootMessage, type LinkState } from "../../api/orderflowSocket";
import { MARK, type FootBar } from "../../lib/footprint";
import { FootprintTab } from "./FootprintTab";

vi.mock("../../api/orderflowSocket", () => ({ openFootprint: vi.fn() }));

const gold = { instrument_id: "binance_usdm:XAUUSDT", symbol: "XAUUSDT", venue: "binance_usdm", base_asset: "XAU", quote_asset: "USDT", tick_size: "0.01", step_size: "0.001", simulated: false } as FeedInstrument;
const T = Date.parse("2026-12-25T15:00:00Z"); // 20:30 IST
const up = MARK.diagonalBuy | MARK.stackedBuy;
const bars: FootBar[] = [
  { t: T, open: 364_400, high: 364_439, low: 364_400, close: 364_430, buy: 27_000, sell: 3_000, trades: 9, poc: 36_441, complete: false, forming: false, rows: [[36_440, 0, 1_000, 0], [36_441, 12_000, 1_000, up], [36_442, 9_000, 1_000, up], [36_443, 6_000, 0, up]] },
  { t: T + 60_000, open: 364_430, high: 364_430, low: 364_430, close: 364_430, buy: 0, sell: 250, trades: 1, poc: 36_443, complete: true, forming: true, rows: [[36_443, 0, 250, 0]] },
];
const message = (more: Partial<FootMessage> = {}): FootMessage => ({ type: "snapshot", status: "VALID", reason: "", best: [364_430, 364_431], first: true, last: true, bars, ...more });

let send: (m: FootMessage) => void;
let link: (l: LinkState) => void;
const close = vi.fn();
const cellsOf = (region: string) => within(screen.getByRole("region", { name: region })).getAllByRole("row").slice(1).map((r) => [...r.querySelectorAll("td")].map((c) => c.textContent));

beforeEach(() => {
  close.mockReset();
  vi.mocked(openFootprint).mockReset().mockImplementation((_id, _params, onMessage, onLink) => { send = onMessage; link = onLink; return close; });
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("Footprint tab", () => {
  it("lists the bars and the rows of the newest one", () => {
    render(<FootprintTab instrument={gold} />);
    expect(vi.mocked(openFootprint).mock.calls[0].slice(0, 2)).toEqual([gold.instrument_id, { interval: "1m", row: 10, bars: 60, ratio: 3, min_qty: "1" }]);
    expect(screen.getByText("Loading the bars…")).toBeTruthy();
    act(() => send(message()));
    expect(cellsOf("Footprint of each bar")).toEqual([
      ["20:31 now", "0.25", "−0.25", "3,644.30 to 3,644.39", "–"],
      ["20:30 partial", "30", "+24", "3,644.10 to 3,644.19", "Buy 3,644.10 to 3,644.39"],
    ]);
    expect(cellsOf("Rows of the chosen bar")).toEqual([["3,644.30 to 3,644.39", "0.25", "0", "−0.25", "POC"]]);
  });

  it("lists another bar when it is chosen, and stays on it while new trades come", () => {
    render(<FootprintTab instrument={gold} />);
    act(() => send(message()));
    fireEvent.click(screen.getByRole("button", { name: "20:30 partial" }));
    const chosen = [
      ["3,644.30 to 3,644.39", "0", "6", "+6", "Buy, stacked"], ["3,644.20 to 3,644.29", "1", "9", "+8", "Buy, stacked"],
      ["3,644.10 to 3,644.19", "1", "12", "+11", "Buy, stacked, POC"], ["3,644.00 to 3,644.09", "1", "0", "−1", "–"],
    ];
    expect(cellsOf("Rows of the chosen bar")).toEqual(chosen);
    act(() => send(message({ type: "update", first: false, bars: [{ ...bars[1], buy: 500, rows: [[36_443, 500, 250, 0]] }] })));
    expect(cellsOf("Rows of the chosen bar")).toEqual(chosen);
    expect(cellsOf("Footprint of each bar")[0][2]).toBe("+0.25");
    fireEvent.click(screen.getByRole("button", { name: "Follow the newest bar" }));
    expect(cellsOf("Rows of the chosen bar")).toHaveLength(1);
  });

  it("asks again for another bar length, row or limit, but not for another look", () => {
    const { unmount } = render(<FootprintTab instrument={gold} />);
    fireEvent.change(screen.getByLabelText("Price row"), { target: { value: "5" } });
    fireEvent.change(screen.getByLabelText("Bar"), { target: { value: "1h" } }); // back to the usual row of that length
    fireEvent.change(screen.getByLabelText("At least"), { target: { value: "4" } });
    fireEvent.change(screen.getByLabelText("From (XAU)"), { target: { value: "0" } });
    expect(vi.mocked(openFootprint).mock.calls.slice(1).map((c) => c[1])).toEqual([
      { interval: "1m", row: 5, bars: 60, ratio: 3, min_qty: "1" }, { interval: "1h", row: 100, bars: 24, ratio: 3, min_qty: "1" },
      { interval: "1h", row: 100, bars: 24, ratio: 4, min_qty: "1" }, { interval: "1h", row: 100, bars: 24, ratio: 4, min_qty: "0" },
    ]);
    fireEvent.change(screen.getByLabelText("Show"), { target: { value: "delta" } });
    fireEvent.change(screen.getByLabelText("Imbalance"), { target: { value: "off" } });
    expect(openFootprint).toHaveBeenCalledTimes(5);
    expect((screen.getByLabelText("At least") as HTMLSelectElement).disabled).toBe(true);
    unmount();
    expect(close).toHaveBeenCalledTimes(5);
  });

  it("asks again in larger rows when the last bars would not fit, once", () => {
    render(<FootprintTab instrument={gold} />);
    act(() => send(message({ bars: [{ ...bars[0], high: 365_000 }] })));
    expect(vi.mocked(openFootprint).mock.calls.map((c) => c[1].row)).toEqual([10, 20]);
    expect(screen.getByText("Loading the bars…")).toBeTruthy();
    act(() => send(message({ bars: [{ ...bars[0], high: 369_000 }] })));
    expect(openFootprint).toHaveBeenCalledTimes(2);
    expect((screen.getByLabelText("Price row") as HTMLSelectElement).value).toBe("20");
  });

  it("says when nothing has traded and when the connection is away", () => {
    render(<FootprintTab instrument={gold} />);
    act(() => send(message({ bars: [] })));
    expect(screen.getByText("No trade has arrived yet.")).toBeTruthy();
    act(() => link({ connected: false, text: "The connection was lost. Connecting again." }));
    expect(screen.getByText(/connection was lost/)).toBeTruthy();
  });

  it("fits the bars to a new width, unless the user has zoomed", () => {
    let written: string[] = [];
    let resize = () => {};
    let width = 390;
    const ctx = new Proxy({}, { get: (_t, name) => (name === "fillText" ? (text: string) => written.push(text) : () => null), set: () => true });
    vi.mocked(HTMLCanvasElement.prototype.getContext).mockReturnValue(ctx as never);
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(() => width);
    vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(560);
    vi.spyOn(window, "requestAnimationFrame").mockImplementation((run) => { run(0); return 0; });
    vi.stubGlobal("ResizeObserver", class { constructor(run: () => void) { resize = run; } observe() {} disconnect() {} });
    const shown = (to: number) => { width = to; written = []; act(() => resize()); return written.filter((t) => t === "×").length; };
    render(<FootprintTab instrument={gold} />);
    act(() => send(message({ bars: Array.from({ length: 20 }, (_, i) => ({ ...bars[1], t: T + i * 60_000 })) })));
    const narrow = shown(390);
    const wide = shown(1300);
    expect(narrow).toBeLessThanOrEqual(3);
    expect(wide).toBeGreaterThan(8);
    fireEvent.click(screen.getByRole("button", { name: "Show fewer bars" }));
    const zoomed = shown(1300);
    expect(zoomed).toBeLessThan(wide);
    expect(shown(1301)).toBe(zoomed);
    vi.unstubAllGlobals();
  });

  it("pauses and goes back to live", () => {
    render(<FootprintTab instrument={gold} />);
    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    fireEvent.click(screen.getByRole("button", { name: "Back to live" }));
    expect(screen.getByRole("button", { name: "Pause" })).toBeTruthy();
  });
});
