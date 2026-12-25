// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { FeedInstrument } from "../../api/orderflowFeed";
import { openDom, type DomMessage, type Ladder, type LinkState } from "../../api/orderflowSocket";
import { DomTab } from "./DomTab";

vi.mock("../../api/orderflowSocket", () => ({ openDom: vi.fn() }));

const gold = { instrument_id: "binance_usdm:XAUUSDT", symbol: "XAUUSDT", venue: "binance_usdm", base_asset: "XAU", quote_asset: "USDT", tick_size: "0.01", step_size: "0.001", simulated: false } as FeedInstrument;
const ladder: Ladder = {
  rows: [[364_414, 0, null, 0, 0], [364_413, 0, 40_000, 2_500, 0], [364_412, 1_250, 0, 0, 700], [364_411, null, 0, 0, 0]],
  imbalance: [[5, "-0.94"], [10, "0.25"], [20, null]], traded_since: Date.parse("2026-12-25T15:00:00Z"), traded_complete: true,
};
const message = (more: Partial<DomMessage> = {}): DomMessage => ({ type: "snapshot", status: "VALID", reason: "", best: [364_412, 364_413], ladder, ...more });

let send: (m: DomMessage) => void;
let link: (l: LinkState) => void;
const close = vi.fn();
const rows = () => within(screen.getByRole("table")).getAllByRole("row").slice(1).map((r) => [...r.children].map((c) => c.textContent));

beforeEach(() => {
  close.mockReset();
  vi.mocked(openDom).mockReset().mockImplementation((_id, _params, onMessage, onLink) => { send = onMessage; link = onLink; return close; });
});
afterEach(cleanup);

describe("DOM tab", () => {
  it("shows the ladder, with unknown prices apart from empty ones", () => {
    render(<DomTab instrument={gold} />);
    expect(vi.mocked(openDom).mock.calls[0].slice(0, 2)).toEqual([gold.instrument_id, { row: 1, half: 15, minutes: 15 }]);
    act(() => send(message()));
    expect(rows()).toEqual([
      ["", "", "3,644.14", "?", ""], ["", "", "3,644.13", "40", "2.5"], ["0.7", "1.25", "3,644.12", "", ""], ["", "?", "3,644.11", "", ""],
    ]);
    expect(screen.getByRole("cell", { name: "Asks: unknown" })).toBeTruthy();
    expect(screen.getByRole("rowheader", { name: "3,644.13, best ask" })).toBeTruthy();
    expect(screen.getByText(/since 20:30 IST/)).toBeTruthy();
  });

  it("shows the balance of the book, and says where it is not known", () => {
    render(<DomTab instrument={gold} />);
    act(() => send(message()));
    const text = screen.getByRole("region", { name: "Book balance" }).textContent;
    expect(text).toContain("Spread0.01");
    expect(text).toContain("Best 5 levels−0.94");
    expect(text).toContain("Best 10 levels+0.25");
    expect(text).toContain("Best 20 levelsNot known that far");
  });

  it("has no button at all, so no order can start here", () => {
    render(<DomTab instrument={gold} />);
    act(() => send(message()));
    expect(screen.queryAllByRole("button")).toEqual([]);
  });

  it("keeps no old quantities without a proven book or a connection", () => {
    render(<DomTab instrument={gold} />);
    act(() => send(message()));
    act(() => send(message({ type: "update", best: null, ladder: { rows: null, imbalance: [], traded_since: null, traded_complete: false } })));
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByText(/no proven order book/)).toBeTruthy();
    act(() => send(message()));
    act(() => send(message({ type: "update", ladder: null, best: [364_411, 364_413] }))); // only the best price moved
    expect(rows()).toHaveLength(4);
    act(() => link({ connected: false, text: "The connection was lost. Connecting again." }));
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("asks again for other rows or another time", () => {
    render(<DomTab instrument={gold} />);
    fireEvent.change(screen.getByLabelText("Price row"), { target: { value: "10" } });
    fireEvent.change(screen.getByLabelText("Rows each side"), { target: { value: "25" } });
    fireEvent.change(screen.getByLabelText("Traded over"), { target: { value: "60" } });
    expect(vi.mocked(openDom).mock.calls.map((c) => c[1])[3]).toEqual({ row: 10, half: 25, minutes: 60 });
    expect(close).toHaveBeenCalledTimes(3);
  });
});
