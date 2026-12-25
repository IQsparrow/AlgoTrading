// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { openIndiaDom, type IndiaContract, type IndiaDomMessage } from "../../api/indiaOrderflow";
import type { LinkState } from "../../api/orderflowSocket";
import { IndiaDomTab } from "./IndiaDomTab";

vi.mock("../../api/indiaOrderflow", () => ({ openIndiaDom: vi.fn() }));

const base = { underlying: "NIFTY", expiry: "2026-12-29", strike: null, lot_size: 65, tick_size: "0.1", depth_levels: 5 } as IndiaContract;
const future = { ...base, id: "F", kind: "FUT" } as IndiaContract;
const call = { ...base, id: "C", kind: "CE", strike: "24000", tick_size: "0.05" } as IndiaContract;
const at = Date.UTC(2026, 11, 29, 4, 15, 5);
const message = (more: Partial<IndiaDomMessage> = {}): IndiaDomMessage => ({
  status: "PROVIDER_AGGREGATED", reason: "", best: [240_000, 240_001],
  data: {
    rows: [[240_003, 0, null, 0, null, 0], [240_002, 0, 195, 0, 325, 0], [240_001, 0, 130, 0, 130, 0], [240_000, 650, 0, 650, 0, 0], [239_999, null, 0, null, 0, 0]],
    imbalance: [[1, "0.67"], [5, null]],
    figures: { spread: "0.1", bid_qty: 650, ask_qty: 325, mid: "24000.05", microprice: "24000.08", weighted_mid: "24000.07", ratio: "2.00", imbalance: "0.33" },
    book_ms: at, last: 240_001, last_qty: 65, last_ms: at, day_volume: 1_300_000, open_interest: null, total_buy_qty: 6500, total_sell_qty: null, levels: 5,
  },
  ...more,
});
const nothing = (status: IndiaDomMessage["status"], reason: string) => message({ status, reason, best: null, data: { ...message().data, rows: null, imbalance: [], figures: null } });

let send: (m: IndiaDomMessage) => void;
let link: (l: LinkState) => void;
const close = vi.fn();
const rows = () => within(screen.getByRole("table")).getAllByRole("row").slice(1).map((r) => [...r.children].map((c) => c.textContent));
const open = () => render(<IndiaDomTab contract={future} />);

beforeEach(() => {
  close.mockReset();
  vi.mocked(openIndiaDom).mockReset().mockImplementation((_id, _params, onMessage, onLink) => { send = onMessage; link = onLink; return close; });
});
afterEach(cleanup);

describe("India DOM tab", () => {
  it("shows the ladder with totals, the last price, and unknown prices apart from empty ones", () => {
    open();
    expect(vi.mocked(openIndiaDom).mock.calls[0].slice(0, 2)).toEqual(["F", { row: 1, half: 10 }]);
    act(() => send(message()));
    expect(rows()).toEqual([
      ["", "", "24,000.3", "?", "?"], ["", "", "24,000.2", "195", "325"], ["", "", "24,000.1", "130", "130"], ["650", "650", "24,000.0", "", ""], ["?", "?", "23,999.9", "", ""],
    ]);
    expect(screen.getByRole("rowheader", { name: "24,000.1, best ask, last traded price" })).toBeTruthy();
    expect(screen.getByRole("cell", { name: "Asks: unknown" })).toBeTruthy();
    expect(screen.getByText("Good")).toBeTruthy();
    expect(screen.getByText("Book of 09:45:05 IST")).toBeTruthy();
    expect(screen.getByText(/best 5 prices on each side, not the whole market/)).toBeTruthy();
  });

  it("shows the figures, in units or in lots, and what the feed did not send as a dash", () => {
    open();
    act(() => send(message()));
    const text = () => screen.getByRole("region", { name: "Book figures" }).textContent;
    expect(text()).toContain("Visible bids650");
    expect(text()).toContain("Middle24,000.05");
    expect(text()).toContain("Best price+0.67");
    expect(text()).toContain("Best 5 levelsNot that many levels");
    expect(text()).toContain("Volume13,00,000");
    expect(text()).toContain("Open interest–");
    fireEvent.change(screen.getByLabelText("Show"), { target: { value: "lots" } });
    expect(rows()[3][1]).toBe("10");
    expect(text()).toContain("Volume20,000");
    expect(screen.getByText(/in lots of 65/)).toBeTruthy();
  });

  it("marks a row that is only partly known with a plus", () => {
    open();
    act(() => send(message({ data: { ...message().data, rows: [[48_000, 650, 0, 650, 0, 1]] } })));
    expect(rows()).toEqual([["650+", "650+", "4,800.0", "", ""]]);
    expect(screen.getByRole("cell", { name: "Bids: at least 650" })).toBeTruthy();
  });

  it("warns about a quiet book, and shows no quantity of a broken one or a closed market", () => {
    open();
    act(() => send(message({ status: "STALE", reason: "no message for 7 s" })));
    expect(screen.getByText("These quantities may be old: no message for 7 s.")).toBeTruthy();
    act(() => send(nothing("UNKNOWN", "market closed")));
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByText("No quantities are shown: market closed.")).toBeTruthy();
    act(() => send(message()));
    act(() => link({ connected: false, text: "The connection was lost. Connecting again." }));
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByText("24,000.05")).toBeNull();
  });

  it("holds the picture while paused, says so, and goes back to live", () => {
    open();
    act(() => send(message()));
    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    act(() => send(message({ data: { ...message().data, rows: [[240_000, 65, 0, 65, 0, 0]] } })));
    expect(rows()).toHaveLength(5);
    expect(screen.getByText("Paused at 09:45:05 IST. The market moves on.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Back to live" }));
    expect(rows()).toEqual([["65", "65", "24,000.0", "", ""]]);
  });

  it("keeps the price in view until it is scrolled by hand, and finds it again", () => {
    open();
    act(() => send(message()));
    const view = screen.getByRole("region", { name: "Ladder" });
    const back = screen.getByRole("button", { name: "Back to the price" }) as HTMLButtonElement;
    expect(back.disabled).toBe(true);
    Object.defineProperty(view, "clientHeight", { value: 200 });
    const best = view.querySelector("tr.is-best") as HTMLElement;
    Object.defineProperty(best, "offsetTop", { value: 900 });
    fireEvent.wheel(view);
    act(() => send(message()));
    expect(view.scrollTop).toBe(0); // left where the reader put it
    fireEvent.click(back);
    expect(view.scrollTop).toBe(800);
    expect(back.disabled).toBe(true);
  });

  it("asks again for another contract or other rows, and drops the old numbers", () => {
    const { rerender } = open();
    act(() => send(message()));
    fireEvent.change(screen.getByLabelText("Price row"), { target: { value: "5" } });
    expect(close).toHaveBeenCalledTimes(1);
    expect(vi.mocked(openIndiaDom).mock.calls[1][1]).toEqual({ row: 5, half: 10 });
    expect(screen.queryByRole("table")).toBeNull();
    rerender(<IndiaDomTab contract={call} />);
    expect(vi.mocked(openIndiaDom).mock.calls[2].slice(0, 2)).toEqual(["C", { row: 5, half: 10 }]);
    expect(close).toHaveBeenCalledTimes(2);
  });

  it("begins with more rows on a feed with a deep book", () => {
    render(<IndiaDomTab contract={{ ...future, depth_levels: 200 }} />);
    expect(vi.mocked(openIndiaDom).mock.calls[0][1]).toEqual({ row: 1, half: 25 });
  });

  it("has no button that could place an order", () => {
    open();
    act(() => send(message()));
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Back to the price", "Pause"]);
  });
});
