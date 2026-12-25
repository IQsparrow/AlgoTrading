// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { FeedInstrument } from "../../api/orderflowFeed";
import { openHeatmap, type HeatMessage, type LinkState } from "../../api/orderflowSocket";
import { HeatmapTab } from "./HeatmapTab";

vi.mock("../../api/orderflowSocket", () => ({ openHeatmap: vi.fn() }));

const gold = {
  instrument_id: "binance_usdm:XAUUSDT", symbol: "XAUUSDT", venue: "binance_usdm", base_asset: "XAU", quote_asset: "USDT", tick_size: "0.01", step_size: "0.001", simulated: false,
} as FeedInstrument;
const T = Date.parse("2026-12-25T15:00:00Z");
/** Rows of 5 ticks from 3,644.00: 1, 0, 250 (straddles the price), 40 XAU. */
const message = (more: Partial<HeatMessage> = {}): HeatMessage => ({
  type: "snapshot", status: "VALID", reason: "", best: [364_412, 364_413], first: true, last: true,
  columns: [{ t: T, first: 72_880, cells: Uint32Array.from([1_000, 0, 250_000, 40_000]), bid: 364_412, ask: 364_413 }], trades: [[1, T + 200, 364_413, 2_500, 1]], ...more,
});

let send: (m: HeatMessage) => void;
let link: (l: LinkState) => void;
const closeLink = vi.fn();

beforeEach(() => {
  closeLink.mockReset();
  vi.mocked(openHeatmap).mockReset().mockImplementation((_id, _params, onMessage, onLink) => { send = onMessage; link = onLink; return closeLink; });
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("Heatmap tab", () => {
  it("opens the contract's heatmap and lists the largest rows as text", () => {
    render(<HeatmapTab instrument={gold} />);
    expect(vi.mocked(openHeatmap).mock.calls[0].slice(0, 2)).toEqual([gold.instrument_id, { row: 5, minutes: 15 }]);
    expect(screen.getByText("Waiting for the first second…")).toBeTruthy();
    act(() => send(message()));
    expect(screen.getByRole("img", { name: /XAUUSDT by second and price, 1 seconds loaded/ })).toBeTruthy();
    const rows = within(screen.getByRole("region", { name: "List of the largest rows" })).getAllByRole("row").slice(1).map((r) => [...r.querySelectorAll("td")].map((c) => c.textContent));
    expect(rows).toEqual([
      ["Bid and ask", "3,644.10 to 3,644.14", "250", "−0.01"],
      ["Ask", "3,644.15 to 3,644.19", "40", "+0.05"],
      ["Bid", "3,644.00 to 3,644.04", "1", "−0.11"],
    ]);
  });

  it("loads again for another row size or history, and closes when left", () => {
    const { unmount } = render(<HeatmapTab instrument={gold} />);
    expect([...(screen.getByLabelText("Price row") as HTMLSelectElement).options].map((o) => o.text)).toEqual(["0.01", "0.02", "0.05", "0.10", "0.20", "0.50", "1.00"]);
    fireEvent.change(screen.getByLabelText("Price row"), { target: { value: "20" } });
    fireEvent.change(screen.getByLabelText("History"), { target: { value: "60" } });
    expect(vi.mocked(openHeatmap).mock.calls.map((c) => c[1])).toEqual([{ row: 5, minutes: 15 }, { row: 20, minutes: 15 }, { row: 20, minutes: 60 }]);
    expect(closeLink).toHaveBeenCalledTimes(2);
    fireEvent.change(screen.getByLabelText("Colour"), { target: { value: "grey" } });
    fireEvent.change(screen.getByLabelText("Colour scale"), { target: { value: "log" } });
    fireEvent.change(screen.getByLabelText("Trades"), { target: { value: "off" } });
    expect(openHeatmap).toHaveBeenCalledTimes(3); // a change of looks loads nothing
    unmount();
    expect(closeLink).toHaveBeenCalledTimes(3);
  });

  it("pauses, by button or by moving the chart, and goes back to live", () => {
    render(<HeatmapTab instrument={gold} />);
    act(() => send(message()));
    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    fireEvent.click(screen.getByRole("button", { name: "Back to live" }));
    fireEvent.keyDown(screen.getByRole("img"), { key: "ArrowLeft" });
    expect(screen.queryByRole("button", { name: "Pause" })).toBeNull();
    fireEvent.keyDown(screen.getByRole("img"), { key: "Home" });
    expect(screen.getByRole("button", { name: "Pause" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Show less time" })); // zooming does not stop it
    expect(screen.getByRole("button", { name: "Pause" })).toBeTruthy();
  });

  it("says why nothing moves while the connection is away", () => {
    render(<HeatmapTab instrument={gold} />);
    act(() => link({ connected: false, text: "The connection was lost. Connecting again." }));
    expect(screen.getByText("The connection was lost. Connecting again.")).toBeTruthy();
    act(() => link({ connected: true, text: "" }));
    expect(screen.queryByText(/connection was lost/)).toBeNull();
  });
});
