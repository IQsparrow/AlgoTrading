// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { apiRequest } from "../api/client";
import type { Instrument } from "../api/types";
import { WATCHLIST_KEY } from "../lib/watchlistStore";
import { Watchlist } from "./Watchlist";

vi.mock("../api/client", () => ({ apiRequest: vi.fn(), errorMessage: (e: Error) => e.message }));

const inst = (id: string, symbol: string, over: Partial<Instrument> = {}): Instrument => ({
  id, symbol, exchange: "NSE", segment: "IDX", name: `${symbol} name`, lot_size: 1, tick_size: "0.05", active: true, ...over,
});
const nifty = inst("i1", "NIFTY 50");
const bank = inst("i2", "BANKNIFTY");
const reliance = inst("i3", "RELIANCE", { segment: "EQ" });

function stored() {
  return JSON.parse(window.localStorage.getItem(WATCHLIST_KEY) ?? "null") as { lists: { id: string; name: string; items: { id: string }[] }[]; activeId: string; seeded: boolean };
}

function seed(lists: { id: string; name: string; items: Instrument[] }[], activeId = lists[0]?.id ?? "") {
  window.localStorage.setItem(WATCHLIST_KEY, JSON.stringify({ version: 1, seeded: true, activeId, lists }));
}

function searchResult(list: Instrument[]) {
  vi.mocked(apiRequest).mockImplementation(async (path: string) => (String(path).includes("segment=IDX") && String(path).includes("limit=10") ? [nifty, bank] : list));
}

beforeEach(() => {
  window.localStorage.clear();
  searchResult([nifty, bank, reliance]);
});
afterEach(() => { cleanup(); vi.resetAllMocks(); window.localStorage.clear(); });

const savedRows = () => within(screen.getByRole("list", { name: /instruments$/ })).getAllByRole("listitem").map((li) => li.querySelector(".sym")?.textContent);

describe("Watchlist: first use and empty list", () => {
  it("fills the default list with indices once and does not refill it on the next visit", async () => {
    const { unmount } = render(<Watchlist selectedId="" onSelect={vi.fn()} />);
    await waitFor(() => expect(savedRows()).toEqual(["NIFTY 50", "BANKNIFTY"]));
    expect((screen.getByLabelText("Watchlist") as HTMLSelectElement).selectedOptions[0]?.textContent).toBe("My watchlist (2)");
    expect(stored().seeded).toBe(true);
    const seedCalls = () => vi.mocked(apiRequest).mock.calls.filter(([p]) => String(p).includes("limit=10")).length;
    expect(seedCalls()).toBe(1);
    unmount();
    render(<Watchlist selectedId="" onSelect={vi.fn()} />);
    await waitFor(() => expect(savedRows()).toEqual(["NIFTY 50", "BANKNIFTY"]));
    expect(seedCalls()).toBe(1);
  });

  it("shows the empty-list state, and an emptied list stays empty", async () => {
    seed([{ id: "l1", name: "My watchlist", items: [] }]);
    render(<Watchlist selectedId="i1" onSelect={vi.fn()} />);
    expect(await screen.findByText(/This list is empty/)).toBeTruthy();
    expect(screen.queryByRole("list", { name: /instruments$/ })).toBeNull();
  });

  it("starts with the default list when the stored data is broken", async () => {
    window.localStorage.setItem(WATCHLIST_KEY, "{not json");
    searchResult([]);
    vi.mocked(apiRequest).mockImplementation(async () => []);
    render(<Watchlist selectedId="i1" onSelect={vi.fn()} />);
    expect(await screen.findByText(/This list is empty/)).toBeTruthy();
    expect((screen.getByLabelText("Watchlist") as HTMLSelectElement).selectedOptions[0]?.textContent).toBe("My watchlist (0)");
  });
});

describe("Watchlist: lists", () => {
  beforeEach(() => seed([{ id: "l1", name: "My watchlist", items: [nifty] }]));

  it("tags an index that is not tradable, in the search results and in a saved list", async () => {
    const vix = inst("i9", "INDIA VIX", { tradable: false });
    seed([{ id: "l1", name: "My watchlist", items: [vix] }]);
    searchResult([vix, nifty]);
    render(<Watchlist selectedId="i1" onSelect={vi.fn()} />);
    await waitFor(() => expect(screen.getAllByText("not tradable").length).toBe(2));
  });

  it("creates a list with validation, makes it active and saves it", async () => {
    render(<Watchlist selectedId="i1" onSelect={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "New list" }));
    const form = screen.getByRole("form", { name: "New list" });
    fireEvent.click(within(form).getByRole("button", { name: "Create list" }));
    expect(within(form).getByText("Name the list.")).toBeTruthy();
    fireEvent.change(within(form).getByLabelText("New list name"), { target: { value: "my WATCHLIST" } });
    fireEvent.click(within(form).getByRole("button", { name: "Create list" }));
    expect(within(form).getByText("A list with this name already exists.")).toBeTruthy();
    fireEvent.change(within(form).getByLabelText("New list name"), { target: { value: "Banks" } });
    fireEvent.click(within(form).getByRole("button", { name: "Create list" }));
    expect(await screen.findByText(/This list is empty/)).toBeTruthy();
    expect((screen.getByLabelText("Watchlist") as HTMLSelectElement).selectedOptions[0]?.textContent).toBe("Banks (0)");
    expect(stored().lists.map((l) => l.name)).toEqual(["My watchlist", "Banks"]);
    expect(screen.queryByRole("form", { name: "New list" })).toBeNull();
  });

  it("renames the active list and refuses another list's name", async () => {
    seed([{ id: "l1", name: "My watchlist", items: [nifty] }, { id: "l2", name: "Banks", items: [] }], "l2");
    render(<Watchlist selectedId="i1" onSelect={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Rename list" }));
    const form = screen.getByRole("form", { name: "Rename list" });
    expect((within(form).getByLabelText("List name") as HTMLInputElement).value).toBe("Banks");
    fireEvent.change(within(form).getByLabelText("List name"), { target: { value: "My watchlist" } });
    fireEvent.click(within(form).getByRole("button", { name: "Save name" }));
    expect(within(form).getByText("A list with this name already exists.")).toBeTruthy();
    fireEvent.change(within(form).getByLabelText("List name"), { target: { value: "Bank names" } });
    fireEvent.click(within(form).getByRole("button", { name: "Save name" }));
    await waitFor(() => expect(stored().lists.map((l) => l.name)).toEqual(["My watchlist", "Bank names"]));
  });

  it("switches lists and shows that list's instruments; clicking one selects it", async () => {
    seed([{ id: "l1", name: "My watchlist", items: [nifty] }, { id: "l2", name: "Banks", items: [bank, reliance] }]);
    const onSelect = vi.fn();
    render(<Watchlist selectedId="i1" onSelect={onSelect} />);
    expect(savedRows()).toEqual(["NIFTY 50"]);
    fireEvent.change(screen.getByLabelText("Watchlist"), { target: { value: "l2" } });
    expect(savedRows()).toEqual(["BANKNIFTY", "RELIANCE"]);
    expect(stored().activeId).toBe("l2");
    fireEvent.click(within(screen.getByRole("list", { name: "Banks instruments" })).getByRole("button", { name: /^RELIANCE/ }));
    expect(onSelect).toHaveBeenCalledWith(reliance);
  });

  it("asks before deleting, deletes only on confirm, and moves to a remaining list", async () => {
    seed([{ id: "l1", name: "My watchlist", items: [nifty] }, { id: "l2", name: "Banks", items: [bank] }], "l2");
    render(<Watchlist selectedId="i1" onSelect={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Delete list" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Delete Banks?")).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(stored().lists).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "Delete list" }));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Delete list" }));
    await waitFor(() => expect(stored().lists.map((l) => l.name)).toEqual(["My watchlist"]));
    expect(savedRows()).toEqual(["NIFTY 50"]);
  });

  it("leaves a fresh empty list when the only list is deleted", async () => {
    render(<Watchlist selectedId="i1" onSelect={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Delete list" }));
    expect(within(await screen.findByRole("dialog")).getByText(/only list, so an empty one takes its place/)).toBeTruthy();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete list" }));
    expect(await screen.findByText(/This list is empty/)).toBeTruthy();
    expect(stored().lists).toHaveLength(1);
    expect(stored().lists[0]?.items).toEqual([]);
    expect(stored().seeded).toBe(true);
  });
});

describe("Watchlist: instruments", () => {
  beforeEach(() => seed([{ id: "l1", name: "My watchlist", items: [nifty] }]));

  it("adds from the search results to the active list, once, and removes", async () => {
    render(<Watchlist selectedId="i1" onSelect={vi.fn()} />);
    const add = await screen.findByRole("button", { name: "Add RELIANCE to My watchlist" });
    fireEvent.click(add);
    await waitFor(() => expect(savedRows()).toEqual(["NIFTY 50", "RELIANCE"]));
    expect((screen.getByRole("button", { name: "Add RELIANCE to My watchlist" }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Add NIFTY 50 to My watchlist" }) as HTMLButtonElement).disabled).toBe(true);
    expect(stored().lists[0]?.items.map((i) => i.id)).toEqual(["i1", "i3"]);
    fireEvent.click(screen.getByRole("button", { name: "Remove NIFTY 50 from My watchlist" }));
    await waitFor(() => expect(savedRows()).toEqual(["RELIANCE"]));
    expect(stored().lists[0]?.items.map((i) => i.id)).toEqual(["i3"]);
  });

  it("reorders with the arrows, disables them at the ends, and keeps the order after a reload", async () => {
    seed([{ id: "l1", name: "My watchlist", items: [nifty, bank, reliance] }]);
    const { unmount } = render(<Watchlist selectedId="i1" onSelect={vi.fn()} />);
    expect((screen.getByRole("button", { name: "Move NIFTY 50 up" }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Move RELIANCE down" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Move RELIANCE up" }));
    fireEvent.click(screen.getByRole("button", { name: "Move NIFTY 50 down" }));
    expect(savedRows()).toEqual(["RELIANCE", "NIFTY 50", "BANKNIFTY"]);
    unmount();
    render(<Watchlist selectedId="i1" onSelect={vi.fn()} />);
    expect(savedRows()).toEqual(["RELIANCE", "NIFTY 50", "BANKNIFTY"]);
  });

  it("keeps the existing search and segment chips, and never takes a forex pair", async () => {
    const fx = inst("fx1", "EURUSD", { exchange: "FX", segment: "FX" });
    searchResult([nifty, fx]);
    render(<Watchlist selectedId="i1" onSelect={vi.fn()} />);
    for (const chip of ["ALL", "IDX", "EQ", "FUT", "OPT"]) expect(screen.getByRole("button", { name: chip })).toBeTruthy();
    fireEvent.click(await screen.findByRole("button", { name: "Add EURUSD to My watchlist" }));
    expect(await screen.findByText("Forex pairs live in the forex workspace, not in this watchlist.")).toBeTruthy();
    expect(savedRows()).toEqual(["NIFTY 50"]);
    expect(vi.mocked(apiRequest).mock.calls.some(([p]) => String(p).includes("exchange="))).toBe(false);
  });

  it("focuses the search box when asked", () => {
    const { rerender } = render(<Watchlist selectedId="i1" onSelect={vi.fn()} focusSearchSignal={0} />);
    rerender(<Watchlist selectedId="i1" onSelect={vi.fn()} focusSearchSignal={1} />);
    expect(document.activeElement).toBe(screen.getByLabelText("Search instruments"));
  });
});
