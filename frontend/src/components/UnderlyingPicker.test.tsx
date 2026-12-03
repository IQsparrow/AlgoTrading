// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState, type ComponentProps } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as fno from "../api/fno";
import type { Underlying } from "../api/fno";
import { UnderlyingPicker } from "./UnderlyingPicker";

vi.mock("../api/fno", () => ({ listUnderlyings: vi.fn() }));

const item = (key: string, over: Partial<Underlying> = {}): Underlying => ({
  key, display_name: `${key} name`, kind: "stock", exchange: "NSE", segment: "NFO", active: true, sample: false, source: "scrip_master",
  aliases: [], strike_step: null, lot_size: 500, spot_instrument_id: null, spot_symbol: null, first_seen: null, last_seen: null, ...over,
});
const page = (items: Underlying[], total = items.length) => ({ items, total, limit: 50, offset: 0 });
const nifty = item("NIFTY", { kind: "index", sample: true, lot_size: 75 });
const sensex = item("SENSEX", { kind: "index", exchange: "BSE", segment: "BFO", lot_size: 20 });
const mm = item("M&M", { lot_size: 700 });
const old = item("OLDCO", { active: false, lot_size: null });

function Harness({ onChange = vi.fn(), ...props }: Partial<ComponentProps<typeof UnderlyingPicker>>) {
  const [value, setValue] = useState("NIFTY");
  return <UnderlyingPicker {...props} value={value} onChange={(key, picked) => { setValue(key); onChange(key, picked); }} />;
}

beforeEach(() => {
  vi.mocked(fno.listUnderlyings).mockResolvedValue(page([mm, nifty, sensex]));
});
afterEach(() => { cleanup(); vi.resetAllMocks(); });

describe("UnderlyingPicker", () => {
  it("lists indices before stocks, split by exchange, with key, name and lot size", async () => {
    render(<Harness />);
    fireEvent.focus(screen.getByRole("combobox", { name: "Underlying" }));
    const list = await screen.findByRole("listbox");
    const groups = within(list).getAllByRole("group").map((g) => g.getAttribute("aria-label"));
    expect(groups).toEqual(["Indices · NSE", "Indices · BSE", "Stocks · NSE"]);
    const option = within(list).getByRole("option", { name: /M&M/ });
    expect(option.textContent).toContain("M&M name");
    expect(option.textContent).toContain("lot 700");
    expect(fno.listUnderlyings).toHaveBeenCalledWith(expect.objectContaining({ search: "", active: true, limit: 50 }), expect.anything());
  });

  it("searches on the server with the typed text and selects with the keyboard", async () => {
    const onChange = vi.fn();
    render(<Harness onChange={onChange} />);
    const box = screen.getByRole("combobox", { name: "Underlying" });
    fireEvent.focus(box);
    await screen.findByRole("listbox");
    vi.mocked(fno.listUnderlyings).mockResolvedValue(page([mm]));
    fireEvent.change(box, { target: { value: "m&m" } });
    await waitFor(() => expect(fno.listUnderlyings).toHaveBeenCalledWith(expect.objectContaining({ search: "m&m" }), expect.anything()));
    await screen.findByRole("option", { name: /M&M/ });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onChange).toHaveBeenCalledWith("M&M", mm);
    expect(screen.queryByRole("listbox")).toBeNull();
    expect((box as HTMLInputElement).value).toBe("M&M");
  });

  it("selects an option by click and passes the restrictions and includeInactive to the API", async () => {
    vi.mocked(fno.listUnderlyings).mockResolvedValue(page([sensex]));
    const onChange = vi.fn();
    render(<Harness onChange={onChange} kind="index" exchange="BSE" includeInactive />);
    fireEvent.focus(screen.getByRole("combobox"));
    fireEvent.click(await screen.findByRole("option", { name: /SENSEX/ }));
    expect(onChange).toHaveBeenCalledWith("SENSEX", sensex);
    const query = vi.mocked(fno.listUnderlyings).mock.calls[0][0];
    expect(query).toMatchObject({ kind: "index", exchange: "BSE", active: undefined });
  });

  it("marks inactive and sample names and says when more names match than are shown", async () => {
    vi.mocked(fno.listUnderlyings).mockResolvedValue(page([nifty, old], 180));
    render(<Harness includeInactive />);
    fireEvent.focus(screen.getByRole("combobox"));
    expect((await screen.findByRole("option", { name: /OLDCO/ })).textContent).toContain("inactive");
    expect(screen.getByRole("option", { name: /NIFTY/ }).textContent).toContain("sample");
    expect(screen.getByText("Showing 2 of 180. Type to narrow the list.")).toBeTruthy();
  });

  it("shows a failed request with Retry and recovers", async () => {
    vi.mocked(fno.listUnderlyings).mockRejectedValueOnce(new Error("list failed"));
    render(<Harness />);
    fireEvent.focus(screen.getByRole("combobox"));
    expect((await screen.findByRole("alert")).textContent).toContain("list failed");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("option", { name: /M&M/ })).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
