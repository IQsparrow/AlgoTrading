// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as paper from "../api/paper";
import type { PaperOrder, PaperOrderDetail } from "../api/types";
import { JournalScreen } from "./JournalScreen";

vi.mock("../api/paper", () => ({ listAccounts: vi.fn(), getOrders: vi.fn(), getOrderDetail: vi.fn() }));

const inst = { symbol: "NIFTY 50", segment: "IDX", expiry: null, strike: null, option_type: null };
function detail(id: string, side: "BUY" | "SELL", qty: number, price: string, fee: string, ts: string, reason = "", status = "FILLED"): PaperOrderDetail {
  return { id, account_id: "a1", deployment_id: null, instrument_id: "i1", instrument: inst, mode: "paper", side, order_type: "MARKET", qty, ref_price: null, status, reason, decided_ts: ts,
    events: [], executions: [{ seq: 1, side, qty, price, fee, ts_utc: ts }] };
}
const details: Record<string, PaperOrderDetail> = {
  o1: detail("o1", "BUY", 75, "24000.05", "20.10", "2026-11-26T04:00:00Z"),
  o2: detail("o2", "SELL", 75, "24010.15", "21.25", "2026-11-26T05:00:00Z", "trailing stop hit"),
  o3: detail("o3", "BUY", 50, "100.00", "1.00", "2026-11-27T04:00:00Z"),
  o4: detail("o4", "SELL", 50, "99.00", "1.00", "2026-11-27T05:00:00Z", "time exit"),
  o5: detail("o5", "BUY", 10, "1", "0", "2026-11-27T06:00:00Z"),
};
const orders = Object.values(details).map((d): PaperOrder => ({ ...d }));

beforeEach(() => {
  window.localStorage.clear();
  vi.mocked(paper.listAccounts).mockResolvedValue([{ id: "a1", name: "Main paper", mode: "paper", base_currency: "INR", capital: "100000", created_at: "" }]);
  vi.mocked(paper.getOrders).mockResolvedValue([...orders, { ...orders[0]!, id: "o6", status: "REJECTED" }]);
  vi.mocked(paper.getOrderDetail).mockImplementation(async (id: string) => details[id]!);
});
afterEach(() => { cleanup(); vi.resetAllMocks(); vi.unstubAllGlobals(); });

describe("Journal", () => {
  it("lists closed trades with exact P&L, exit reasons, day subtotals and the open position", async () => {
    render(<JournalScreen />);
    const table = await screen.findByRole("region", { name: "Journal trades" });
    await waitFor(() => expect(within(table).getAllByRole("row").length).toBe(1 + 2 + 2));
    expect(within(table).getByText("trailing stop hit")).toBeTruthy();
    expect(within(table).getByText("time exit")).toBeTruthy();
    expect(within(table).getAllByText("+716.15").length).toBe(2); // the trade and its day total
    expect(within(table).getAllByText("2026-11-26 total").length + within(table).getAllByText("2026-11-27 total").length).toBe(2);
    expect(screen.getByText(/Still open, so not listed: NIFTY 50 LONG 10/)).toBeTruthy();
    expect(paper.getOrderDetail).not.toHaveBeenCalledWith("o6");
    expect(screen.getByText("PAPER")).toBeTruthy();
  });

  it("totals the shown trades and filters by day and symbol", async () => {
    render(<JournalScreen />);
    await screen.findByText("trailing stop hit");
    expect(screen.getByLabelText("Net P&L").textContent).toContain("+664.15"); // 716.15 - 52.00
    fireEvent.change(screen.getByLabelText("From (IST day)"), { target: { value: "2026-11-27" } });
    expect(screen.queryByText("trailing stop hit")).toBeNull();
    expect(screen.getByText("time exit")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Symbol"), { target: { value: "reliance" } });
    expect(await screen.findByText("No trades match these filters.")).toBeTruthy();
  });

  it("exports the visible rows as CSV with the API numbers", async () => {
    let blob: Blob | null = null;
    vi.stubGlobal("URL", { createObjectURL: (b: Blob) => { blob = b; return "blob:x"; }, revokeObjectURL: vi.fn() });
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    render(<JournalScreen />);
    await screen.findByText("time exit");
    fireEvent.change(screen.getByLabelText("From (IST day)"), { target: { value: "2026-11-27" } });
    fireEvent.click(screen.getByRole("button", { name: "Export CSV" }));
    expect(click).toHaveBeenCalledOnce();
    const text = await (blob as unknown as Blob).text();
    expect(text).toContain("2026-11-27,NIFTY 50,LONG,50,2026-11-27T04:00:00Z,100.00,2026-11-27T05:00:00Z,99.00,-50.00,2.00,-52.00,time exit");
    expect(text).not.toContain("trailing stop hit");
    click.mockRestore();
  });

  it("saves a note and tags in localStorage and shows them again after a remount", async () => {
    const { unmount } = render(<JournalScreen />);
    await screen.findByText("time exit");
    fireEvent.click(screen.getAllByRole("button", { name: /Add note for NIFTY 50/ })[0]!);
    const form = await screen.findByRole("form", { name: "Trade note" });
    fireEvent.change(within(form).getByLabelText("Note"), { target: { value: "sold into weakness" } });
    fireEvent.change(within(form).getByLabelText("Tags"), { target: { value: "late, Fear, late" } });
    fireEvent.click(within(form).getByRole("button", { name: "Save note" }));
    expect(await screen.findByText("sold into weakness")).toBeTruthy();
    expect(screen.getByText("Fear")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /o3\.1/ })).toBeNull(); // no raw ids in names
    expect(JSON.parse(window.localStorage.getItem("algo.journal.notes.v1") ?? "{}")).toMatchObject({ "o3.1>o4.1": { note: "sold into weakness", tags: ["late", "Fear"] } });
    unmount();
    render(<JournalScreen />);
    expect(await screen.findByText("sold into weakness")).toBeTruthy();
  });

  it("shows empty states, loading progress and an error with Retry", async () => {
    vi.mocked(paper.listAccounts).mockResolvedValueOnce([]);
    render(<JournalScreen />);
    expect(await screen.findByText(/No paper account yet/)).toBeTruthy();
    cleanup();
    vi.mocked(paper.getOrders).mockResolvedValueOnce([]);
    render(<JournalScreen />);
    expect(await screen.findByText("No closed trades yet.")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Export CSV" }) as HTMLButtonElement).disabled).toBe(true);
    cleanup();
    vi.mocked(paper.getOrders).mockRejectedValueOnce(new Error("orders down"));
    render(<JournalScreen />);
    expect(await screen.findByText("orders down")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("time exit")).toBeTruthy();
  });
});
