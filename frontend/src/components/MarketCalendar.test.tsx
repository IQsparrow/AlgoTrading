// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as market from "../api/market";
import { MarketCalendar } from "./MarketCalendar";

vi.mock("../api/market", () => ({ getHolidays: vi.fn(), putHolidays: vi.fn() }));

const one = { holidays: [{ day: "2026-12-25", name: "Christmas" }], holidays_loaded: true };

beforeEach(() => vi.mocked(market.getHolidays).mockResolvedValue(one));
afterEach(() => { cleanup(); vi.resetAllMocks(); });

describe("Market calendar", () => {
  it("shows Saved after a save and hides it as soon as the list changes again", async () => {
    vi.mocked(market.putHolidays).mockResolvedValue({ holidays: [], holidays_loaded: true });
    const onSaved = vi.fn();
    render(<MarketCalendar role="owner" onSaved={onSaved} />);
    await screen.findByText("Christmas");
    fireEvent.click(screen.getByRole("button", { name: /Remove/ }));
    fireEvent.click(screen.getByRole("button", { name: /^Save/ }));
    expect(await screen.findByText(/Saved\. The top bar now uses this calendar\./)).toBeTruthy();
    expect(onSaved).toHaveBeenCalledOnce();
    fireEvent.change(screen.getByLabelText(/Date/i), { target: { value: "2026-12-24" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(screen.queryByText(/Saved\. The top bar/)).toBeNull());
  });

  it("does not show a stale Saved when the saved list is then emptied by removal", async () => {
    vi.mocked(market.putHolidays).mockResolvedValue({ holidays: [{ day: "2026-12-25", name: "Christmas" }, { day: "2026-12-26", name: "Boxing" }], holidays_loaded: true });
    render(<MarketCalendar role="owner" onSaved={vi.fn()} />);
    await screen.findByText("Christmas");
    fireEvent.change(screen.getByLabelText(/Date/i), { target: { value: "2026-12-26" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    fireEvent.click(screen.getByRole("button", { name: /^Save/ }));
    await screen.findByText(/Saved\. The top bar/);
    for (const remove of screen.getAllByRole("button", { name: /Remove/ })) fireEvent.click(remove);
    await waitFor(() => expect(screen.queryByText(/Saved\. The top bar/)).toBeNull());
  });
});
