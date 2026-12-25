// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { openIndiaHeatmap, type IndiaContract, type IndiaHeatMessage } from "../../api/indiaOrderflow";
import type { LinkState } from "../../api/orderflowSocket";
import { IndiaHeatmapTab } from "./IndiaHeatmapTab";

vi.mock("../../api/indiaOrderflow", () => ({ openIndiaHeatmap: vi.fn() }));

const T = Date.parse("2026-12-29T04:15:00Z");
const future = { id: "NSE_FO:NIFTY:2026-12-29:FUT", underlying: "NIFTY", kind: "FUT", expiry: "2026-12-29", strike: null, lot_size: 65, tick_size: "0.1", depth_levels: 5, heatmap_minutes: 60 } as IndiaContract;
/** 24,000.00 to 24,000.30: 130, 0, 650 bid and 1,300 ask. */
const message = (more: Partial<IndiaHeatMessage> = {}): IndiaHeatMessage => ({
  status: "PROVIDER_AGGREGATED", reason: "", best: [240_002, 240_003], first: true, last: true, trades: [],
  columns: [{ t: T, first: 240_000, cells: Uint32Array.from([130, 0, 650, 1300]), bid: 240_002, ask: 240_003, last: 240_002, stale: false }], ...more,
});
const texts = (label: string) => [...(screen.getByLabelText(label) as HTMLSelectElement).options].map((o) => o.text);
let send: (m: IndiaHeatMessage) => void;
let link: (l: LinkState) => void;
const close = vi.fn();

beforeEach(() => {
  close.mockReset();
  vi.mocked(openIndiaHeatmap).mockReset().mockImplementation((_id, _params, onMessage, onLink) => { send = onMessage; link = onLink; return close; });
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("the Indian heatmap", () => {
  it("opens the contract by the tick, says how deep the feed goes and lists the largest rows", () => {
    render(<IndiaHeatmapTab contract={future} simulated={false} />);
    expect(vi.mocked(openIndiaHeatmap).mock.calls[0].slice(0, 2)).toEqual([future.id, { row: 1, minutes: 15 }]);
    expect(screen.getByText("Waiting for the first second…")).toBeTruthy();
    act(() => send(message()));
    expect(screen.getByText("Good")).toBeTruthy();
    expect(screen.getByText("Visible depth heatmap — limited to the provider's available market-depth levels: the best 5 prices a side")).toBeTruthy();
    expect(screen.getByRole("img", { name: /NIFTY future, 29 Dec by second and price, 1 seconds loaded/ })).toBeTruthy();
    const rows = within(screen.getByRole("region", { name: "List of the largest rows" })).getAllByRole("row").slice(1).map((r) => [...r.querySelectorAll("td")].map((c) => c.textContent));
    expect(rows).toEqual([
      ["Ask", "24,000.3", "1,300", "20", "+0.1"],
      ["Bid", "24,000.2", "650", "10", "−0.1"],
      ["Bid", "24,000.0", "130", "2", "−0.3"],
    ].map((r) => r.map((c, i) => (i === 1 ? expect.stringContaining(c) : i === 4 ? expect.any(String) : c))));
  });

  it("offers what the feed can fill: small rows for few levels, a shorter past for many", () => {
    render(<IndiaHeatmapTab contract={future} simulated />);
    expect(texts("Price row")).toEqual(["0.1", "0.2", "0.5"]);
    expect(texts("History")).toEqual(["5 minutes", "15 minutes", "30 minutes", "60 minutes"]);
    cleanup();
    render(<IndiaHeatmapTab contract={{ ...future, depth_levels: 200, heatmap_minutes: 15 }} simulated />);
    expect(texts("Price row")).toHaveLength(7);
    expect(texts("History")).toEqual(["5 minutes", "15 minutes"]);
    expect(vi.mocked(openIndiaHeatmap).mock.lastCall?.[1]).toEqual({ row: 5, minutes: 15 });
  });

  it("loads again for another row or history, not for another look, and closes when left", () => {
    const { unmount } = render(<IndiaHeatmapTab contract={future} simulated />);
    fireEvent.change(screen.getByLabelText("Price row"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("History"), { target: { value: "60" } });
    for (const [label, value] of [["Colour", "amber"], ["Colour scale", "log"], ["Candles", "1"], ["Hide below", "650"]]) fireEvent.change(screen.getByLabelText(label), { target: { value } });
    expect(vi.mocked(openIndiaHeatmap).mock.calls.map((c) => c[1])).toEqual([{ row: 1, minutes: 15 }, { row: 2, minutes: 15 }, { row: 2, minutes: 60 }]);
    unmount();
    expect(close).toHaveBeenCalledTimes(3);
  });

  it("says why nothing moves, and takes the state away with the connection", () => {
    render(<IndiaHeatmapTab contract={future} simulated />);
    act(() => send(message({ status: "UNKNOWN", reason: "market closed", columns: [], best: null })));
    expect(screen.getByText("Visible depth heatmap — limited to the provider's available market-depth levels: the best 5 prices a side · market closed")).toBeTruthy();
    act(() => link({ connected: false, text: "The connection was lost. Connecting again." }));
    expect(screen.getByText(/connection was lost/)).toBeTruthy();
    expect(screen.queryByText("No data")).toBeNull();
  });
});
