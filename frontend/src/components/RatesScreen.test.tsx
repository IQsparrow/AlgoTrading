// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../api/rates";
import type { RateSet, RatesFull } from "../api/rates";
import { RatesScreen } from "./RatesScreen";

vi.mock("../api/rates", () => ({
  getRatesFull: vi.fn(), listRateSets: vi.fn(), createRateSet: vi.fn(), updateRateSet: vi.fn(), deleteRateSet: vi.fn(),
  activateRateSet: vi.fn(), switchToBuiltinRates: vi.fn(), getRates: vi.fn(),
}));

const values = { gst: "0.18", brokerage_flat_inr: "20", equity_intraday: { gst_rate: "0.18" }, margin_pct: { NIFTY: "0.10", DEFAULT: "0.15" } };
const full: RatesFull = {
  rates_as_of: "2026-04-01", status: "RATES_TO_REVIEW", caveat: "Placeholders pending review.", rate_set: null, values, builtin_values: values,
  fields: [
    { key: "gst", label: "GST on charges", kind: "fraction", group: "fno" },
    { key: "brokerage_flat_inr", label: "F&O brokerage per order", kind: "amount", group: "fno" },
    { key: "gst_rate", label: "Equity GST", kind: "fraction", group: "equity_intraday" },
    { key: "margin_pct", label: "Margin", kind: "fraction_map", group: "margin" },
  ],
};
const draft: RateSet = { id: "d1", version: 2, label: "April draft", status: "DRAFT", reviewed: false, rates_as_of: "2026-04-01", note: "", values: { gst: "0.19" }, created_at: "2026-04-01T00:00:00Z", activated_at: null };
const archived: RateSet = { ...draft, id: "a1", version: 1, label: "Old", status: "ARCHIVED", activated_at: "2026-03-01T00:00:00Z" };

beforeEach(() => {
  vi.mocked(api.getRatesFull).mockResolvedValue(full);
  vi.mocked(api.listRateSets).mockResolvedValue({ items: [draft, archived] });
});
afterEach(() => { cleanup(); vi.resetAllMocks(); });

const btn = (name: string) => screen.getByRole("button", { name }) as HTMLButtonElement;

describe("Charges and margin", () => {
  it("shows the built-in banner with the caveat, the grouped rates and read-only history", async () => {
    render(<RatesScreen role="member" />);
    expect(await screen.findByText(/Built-in placeholder rates/)).toBeTruthy();
    expect(screen.getByText(/Placeholders pending review/)).toBeTruthy();
    expect(screen.getByText(/RATES TO REVIEW/)).toBeTruthy();
    expect(screen.getAllByText("18.0000%", { selector: "td" }).length).toBe(2);
    expect(within(screen.getByRole("region", { name: "Margin in force" })).getByText("NIFTY")).toBeTruthy();
    const history = within(screen.getByRole("region", { name: "Rate sets" }));
    expect(history.getByText("April draft")).toBeTruthy();
    expect(history.getByText("Read only")).toBeTruthy();
  });

  it("disables every write for a member with Owner only", async () => {
    render(<RatesScreen role="member" />);
    await screen.findByText(/Built-in placeholder rates/);
    for (const name of ["New rate set", "Use built-in rates", "Edit", "Activate", "Delete"]) expect(btn(name).disabled).toBe(true);
    expect(screen.getAllByText("Owner only").length).toBeGreaterThan(0);
  });

  it("shows an owner rate set as in force", async () => {
    vi.mocked(api.getRatesFull).mockResolvedValue({ ...full, rate_set: { version: 3, label: "April" }, status: "REVIEWED" });
    render(<RatesScreen role="owner" />);
    expect(await screen.findByText(/Rate set v3 — April/)).toBeTruthy();
    expect(btn("Use built-in rates").disabled).toBe(false);
  });

  it("saves a draft sending only changed values as strings", async () => {
    vi.mocked(api.createRateSet).mockResolvedValue(draft);
    render(<RatesScreen role="owner" />);
    await screen.findByText(/Built-in placeholder rates/);
    fireEvent.click(btn("New rate set"));
    const form = await screen.findByRole("form", { name: "Rate set" });
    expect((within(form).getByLabelText("GST on charges") as HTMLInputElement).value).toBe("0.18");
    fireEvent.click(within(form).getByRole("button", { name: "Save draft" }));
    expect(await within(form).findByText("Enter a label.")).toBeTruthy();
    expect(api.createRateSet).not.toHaveBeenCalled();
    fireEvent.change(within(form).getByLabelText("Label"), { target: { value: "May" } });
    fireEvent.change(within(form).getByLabelText("GST on charges"), { target: { value: "0.19" } });
    expect(within(form).getByText(/Changed \(built-in 0.18\)/)).toBeTruthy();
    fireEvent.click(within(form).getByRole("button", { name: "Save draft" }));
    await waitFor(() => expect(api.createRateSet).toHaveBeenCalledOnce());
    expect(vi.mocked(api.createRateSet).mock.calls[0]?.[0]).toMatchObject({ label: "May", values: { gst: "0.19" } });
  });

  it("blocks a bad number and an unnamed margin row", async () => {
    render(<RatesScreen role="owner" />);
    await screen.findByText(/Built-in placeholder rates/);
    fireEvent.click(btn("New rate set"));
    const form = await screen.findByRole("form", { name: "Rate set" });
    fireEvent.change(within(form).getByLabelText("Label"), { target: { value: "x" } });
    fireEvent.change(within(form).getByLabelText("F&O brokerage per order"), { target: { value: "abc" } });
    fireEvent.click(within(form).getByRole("button", { name: "Add underlying" }));
    fireEvent.click(within(form).getByRole("button", { name: "Save draft" }));
    expect((await within(form).findAllByText("Enter a number such as 0.0003.")).length).toBe(2);
    expect(api.createRateSet).not.toHaveBeenCalled();
  });

  it("activates after a confirm that states the consequence, sending reviewed from the checkbox", async () => {
    vi.mocked(api.activateRateSet).mockResolvedValue({ ...draft, status: "ACTIVE" });
    const onChanged = vi.fn();
    render(<RatesScreen role="owner" onChanged={onChanged} />);
    await screen.findByText(/Built-in placeholder rates/);
    fireEvent.click(btn("Activate"));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/apply to every user from the next fill. Stored results keep the rates/)).toBeTruthy();
    fireEvent.click(within(dialog).getByLabelText(/I checked these against the exchange and broker schedules/));
    fireEvent.click(within(dialog).getByRole("button", { name: "Activate" }));
    await waitFor(() => expect(api.activateRateSet).toHaveBeenCalledWith("d1", true));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
  });

  it("activates unreviewed when the box is not ticked, and confirms before built-in and delete", async () => {
    vi.mocked(api.activateRateSet).mockResolvedValue({ ...draft, status: "ACTIVE" });
    vi.mocked(api.deleteRateSet).mockResolvedValue(null);
    vi.mocked(api.getRatesFull).mockResolvedValue({ ...full, rate_set: { version: 3, label: "April" } });
    vi.mocked(api.switchToBuiltinRates).mockResolvedValue(full);
    render(<RatesScreen role="owner" />);
    await screen.findByText(/Rate set v3/);
    fireEvent.click(btn("Activate"));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Activate" }));
    await waitFor(() => expect(api.activateRateSet).toHaveBeenCalledWith("d1", false));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    fireEvent.click(btn("Delete"));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancel" }));
    expect(api.deleteRateSet).not.toHaveBeenCalled();
    fireEvent.click(btn("Use built-in rates"));
    expect(api.switchToBuiltinRates).not.toHaveBeenCalled();
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Use built-in rates" }));
    await waitFor(() => expect(api.switchToBuiltinRates).toHaveBeenCalledOnce());
  });

  it("shows an error with Retry and an empty history", async () => {
    vi.mocked(api.getRatesFull).mockRejectedValueOnce(new Error("rates down"));
    vi.mocked(api.listRateSets).mockResolvedValue({ items: [] });
    render(<RatesScreen role="owner" />);
    expect(await screen.findByText("rates down")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText(/No rate sets yet/)).toBeTruthy();
  });
});
