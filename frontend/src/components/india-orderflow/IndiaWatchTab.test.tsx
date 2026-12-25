// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { listUnderlyings, type Underlying } from "../../api/fno";
import * as api from "../../api/indiaOrderflow";
import type { IndiaWatch, IndiaWatchList } from "../../api/indiaOrderflow";
import { IndiaWatchTab } from "./IndiaWatchTab";

vi.mock("../../api/indiaOrderflow", () => ({ getIndiaWatchList: vi.fn(), saveIndiaWatchList: vi.fn() }));
vi.mock("../../api/fno", () => ({ listUnderlyings: vi.fn() }));

const nifty: IndiaWatch = { underlying: "NIFTY", exchange: "NSE", future: true, next_future: false, strikes_around: 0, option_expiries: 1 };
const bank: IndiaWatch = { ...nifty, underlying: "BANKNIFTY", strikes_around: null };
const list: IndiaWatchList = { items: [nifty, bank], chosen: false, limit: 20 };
const sensex = { key: "SENSEX", display_name: "SENSEX", kind: "index", exchange: "BSE", segment: "BFO", active: true, sample: false, source: "scrip_master", aliases: [], strike_step: null, lot_size: 20, spot_instrument_id: null, spot_symbol: null, first_seen: null, last_seen: null } as Underlying;
const row = (name: string) => within(screen.getByRole("listitem", { name }));
const pick = (name: string, label: string, value: string) => fireEvent.change(row(name).getByLabelText(label), { target: { value } });
const button = (name: string) => screen.getByRole("button", { name }) as HTMLButtonElement;
async function add(name: string) {
  fireEvent.focus(screen.getByLabelText("Add a name"));
  fireEvent.click(await screen.findByRole("option", { name: new RegExp(name) }));
}
async function open(running = false) {
  const saved = vi.fn();
  render(<IndiaWatchTab running={running} onSaved={saved} />);
  await screen.findByText("6 of 20 contracts"); // 4 for NIFTY, 2 for BANKNIFTY
  return saved;
}

afterEach(cleanup);
beforeEach(() => {
  vi.mocked(api.getIndiaWatchList).mockReset().mockResolvedValue(list);
  vi.mocked(api.saveIndiaWatchList).mockReset().mockImplementation((items) => Promise.resolve({ items, chosen: true, limit: 20 }));
  vi.mocked(listUnderlyings).mockReset().mockResolvedValue({ items: [sensex], total: 1, limit: 50, offset: 0 });
});

describe("the Indian watch list", () => {
  it("changes, adds, orders, removes and saves", async () => {
    const saved = await open(true);
    expect(button("Save").disabled).toBe(true);
    pick("NIFTY", "Futures", "11");
    pick("NIFTY", "Options", "1");
    pick("NIFTY", "Option expiries", "2");
    expect(screen.getByText("17 of 20 contracts")).toBeTruthy(); // 3 + 2 * 3 * 2, and 2
    await add("SENSEX");
    fireEvent.click(button("Move SENSEX up"));
    fireEvent.click(button("Remove BANKNIFTY"));
    fireEvent.click(button("Save"));
    await waitFor(() => expect(saved).toHaveBeenCalled());
    expect(api.saveIndiaWatchList).toHaveBeenCalledWith([
      { ...nifty, next_future: true, strikes_around: 1, option_expiries: 2 },
      { ...bank, underlying: "SENSEX", exchange: "BSE" },
    ]);
    expect(await screen.findByText(/The feed starts again with this list/)).toBeTruthy();
    expect(button("Save").disabled).toBe(true);
  });

  it("asks for expiries only with options, and names a repeated name", async () => {
    vi.mocked(listUnderlyings).mockResolvedValue({ items: [{ ...sensex, key: "NIFTY", exchange: "NSE" }], total: 1, limit: 50, offset: 0 });
    await open();
    expect((row("BANKNIFTY").getByLabelText("Option expiries") as HTMLSelectElement).disabled).toBe(true);
    expect((row("NIFTY").getByLabelText("Option expiries") as HTMLSelectElement).disabled).toBe(false);
    await add("NIFTY");
    expect(screen.getByText("NIFTY is already on the list.")).toBeTruthy();
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
  });

  it("cannot save a list over the limit or an empty one, and undo brings the old one back", async () => {
    await open();
    pick("NIFTY", "Options", "5");
    expect(screen.getByText(/streams 20 contracts at most/)).toBeTruthy();
    expect(button("Save").disabled).toBe(true);
    fireEvent.click(button("Remove NIFTY"));
    fireEvent.click(button("Remove BANKNIFTY"));
    expect(screen.getByText("Add at least one name.")).toBeTruthy();
    expect(button("Save").disabled).toBe(true);
    fireEvent.click(button("Undo changes"));
    expect(screen.getByText("6 of 20 contracts")).toBeTruthy();
  });

  it("keeps the changes when the server refuses them, and reads again after a failure", async () => {
    vi.mocked(api.saveIndiaWatchList).mockRejectedValue(new Error("BANKNIFTY is not in the current list of F&O names"));
    await open();
    pick("BANKNIFTY", "Futures", "00");
    fireEvent.click(button("Save"));
    expect(await screen.findByText(/not in the current list/)).toBeTruthy();
    expect(screen.getByText("5 of 20 contracts")).toBeTruthy();
    cleanup();
    vi.mocked(api.getIndiaWatchList).mockRejectedValueOnce(new Error("down"));
    render(<IndiaWatchTab running={false} onSaved={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
    expect(await screen.findByText("6 of 20 contracts")).toBeTruthy();
  });
});
