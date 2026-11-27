// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as paper from "../api/paper";
import type { ClosedTrade, TradesPage } from "../api/paper";
import { JournalScreen } from "./JournalScreen";

vi.mock("../api/paper", () => ({ listAccounts: vi.fn(), getTrades: vi.fn() }));

const inst = { symbol: "NIFTY 50", segment: "IDX", expiry: null, strike: null, option_type: null };
function trade(id: string, day: string, exitTs: string, over: Partial<ClosedTrade> = {}): ClosedTrade {
  return { id, instrument_id: "i1", instrument: inst, deployment_id: null, direction: "LONG", qty: 75, entry_order_id: `e-${id}`, entry_ts: "2026-11-26T04:00:00+00:00", entry_price: "24000.050000",
    exit_order_id: `x-${id}`, exit_ts: exitTs, exit_price: "24010.150000", exit_day_ist: day, gross: "757.500000", costs: "41.350000", net: "716.150000", exit_reason: "trailing stop hit", ...over };
}
const page: TradesPage = {
  total: 2, truncated: false, open: [{ instrument_id: "i2", instrument: { ...inst, symbol: "RELIANCE", segment: "EQ" }, deployment_id: null, direction: "LONG", qty: 10, entry_ts: "2026-11-27T06:00:00+00:00", entry_price: "1.000000" }],
  items: [
    trade("T2", "2026-11-27", "2026-11-27T05:00:00+00:00", { gross: "-50.000000", costs: "2.000000", net: "-52.000000", exit_reason: "time exit" }),
    trade("T1", "2026-11-26", "2026-11-26T05:00:00+00:00"),
  ],
};

beforeEach(() => {
  window.localStorage.clear();
  vi.mocked(paper.listAccounts).mockResolvedValue([{ id: "a1", name: "Main paper", mode: "paper", base_currency: "INR", capital: "100000", created_at: "" }]);
  vi.mocked(paper.getTrades).mockResolvedValue(page);
});
afterEach(() => { cleanup(); vi.resetAllMocks(); vi.unstubAllGlobals(); });

describe("Journal", () => {
  it("reads the trades route, groups by exit day with exact subtotals, and lists still-open lots", async () => {
    render(<JournalScreen />);
    const table = await screen.findByRole("region", { name: "Journal trades" });
    await waitFor(() => expect(within(table).getAllByRole("row").length).toBe(1 + 2 + 2));
    expect(paper.getTrades).toHaveBeenCalledWith("a1", {});
    expect(within(table).getByText("trailing stop hit")).toBeTruthy();
    expect(within(table).getByText("time exit")).toBeTruthy();
    expect(within(table).getAllByText("+716.15").length).toBe(2); // the trade and its day total
    expect(screen.getByLabelText("Net P&L").textContent).toContain("+664.15"); // 716.15 - 52.00
    const open = screen.getByRole("region", { name: "Still open" });
    expect(within(open).getByText(/RELIANCE LONG 10 at 1.000000/)).toBeTruthy();
    expect(screen.queryByText(/Showing the newest/)).toBeNull();
  });

  it("sends the IST day range as [from, to) and filters the symbol in the browser", async () => {
    render(<JournalScreen />);
    await screen.findByText("time exit");
    fireEvent.change(screen.getByLabelText("From (IST day)"), { target: { value: "2026-11-27" } });
    fireEvent.change(screen.getByLabelText("To (IST day)"), { target: { value: "2026-11-27" } });
    await waitFor(() => expect(paper.getTrades).toHaveBeenLastCalledWith("a1", { from: "2026-11-27T00:00:00+05:30", to: "2026-11-28T00:00:00+05:30" }));
    fireEvent.change(screen.getByLabelText("Symbol"), { target: { value: "reliance" } });
    expect(await screen.findByText("No trades match these filters.")).toBeTruthy();
  });

  it("says when the list was cut", async () => {
    vi.mocked(paper.getTrades).mockResolvedValue({ ...page, total: 812, truncated: true });
    render(<JournalScreen />);
    expect(await screen.findByText("Showing the newest 2 of 812; narrow the dates.")).toBeTruthy();
  });

  it("exports CSV with exact numbers, and adds day subtotals only when ticked", async () => {
    let blob: Blob | null = null;
    vi.stubGlobal("URL", { createObjectURL: (b: Blob) => { blob = b; return "blob:x"; }, revokeObjectURL: vi.fn() });
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    render(<JournalScreen />);
    await screen.findByText("time exit");
    fireEvent.click(screen.getByRole("button", { name: "Export CSV" }));
    let text = await (blob as unknown as Blob).text();
    expect(text).toContain("2026-11-27,NIFTY 50,LONG,75,2026-11-26T04:00:00+00:00,24000.050000,2026-11-27T05:00:00+00:00,24010.150000,-50.000000,2.000000,-52.000000,time exit");
    expect(text).not.toContain("Day total");
    fireEvent.click(screen.getByLabelText("Include day subtotals"));
    fireEvent.click(screen.getByRole("button", { name: "Export CSV" }));
    text = await (blob as unknown as Blob).text();
    expect(text).toContain("2026-11-27,Day total,,1,,,,,-50.000000,2.000000,-52.000000");
    expect(click).toHaveBeenCalledTimes(2);
    click.mockRestore();
  });

  it("keys notes on the trade id and shows them again after a remount", async () => {
    const { unmount } = render(<JournalScreen />);
    await screen.findByText("time exit");
    fireEvent.click(screen.getAllByRole("button", { name: /Add note for NIFTY 50/ })[0]!);
    const form = await screen.findByRole("form", { name: "Trade note" });
    fireEvent.change(within(form).getByLabelText("Note"), { target: { value: "sold into weakness" } });
    fireEvent.change(within(form).getByLabelText("Tags"), { target: { value: "late, Fear, late" } });
    fireEvent.click(within(form).getByRole("button", { name: "Save note" }));
    expect(await screen.findByText("sold into weakness")).toBeTruthy();
    expect(screen.getByText("Fear")).toBeTruthy();
    expect(JSON.parse(window.localStorage.getItem("algo.journal.notes.v1") ?? "{}")).toEqual({ T2: { note: "sold into weakness", tags: ["late", "Fear"] } });
    unmount();
    render(<JournalScreen />);
    expect(await screen.findByText("sold into weakness")).toBeTruthy();
  });

  it("migrates a note saved under the old order-id key to the trade id, once", async () => {
    window.localStorage.setItem("algo.journal.notes.v1", JSON.stringify({ "e-T1.1>x-T1.1": { note: "from before", tags: ["old"] } }));
    render(<JournalScreen />);
    expect(await screen.findByText("from before")).toBeTruthy();
    await waitFor(() => expect(JSON.parse(window.localStorage.getItem("algo.journal.notes.v1") ?? "{}")).toEqual({ T1: { note: "from before", tags: ["old"] } }));
  });

  it("shows empty states and an error with Retry", async () => {
    vi.mocked(paper.listAccounts).mockResolvedValueOnce([]);
    render(<JournalScreen />);
    expect(await screen.findByText(/No paper account yet/)).toBeTruthy();
    cleanup();
    vi.mocked(paper.getTrades).mockResolvedValueOnce({ items: [], total: 0, truncated: false, open: [] });
    render(<JournalScreen />);
    expect(await screen.findByText("No closed trades yet.")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Export CSV" }) as HTMLButtonElement).disabled).toBe(true);
    cleanup();
    vi.mocked(paper.getTrades).mockRejectedValueOnce(new Error("trades down"));
    render(<JournalScreen />);
    expect(await screen.findByText("trades down")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("time exit")).toBeTruthy();
  });
});
