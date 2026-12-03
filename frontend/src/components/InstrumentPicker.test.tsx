// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { apiRequest } from "../api/client";
import type { Instrument } from "../api/types";
import { InstrumentPicker } from "./InstrumentPicker";

vi.mock("../api/client", () => ({ apiRequest: vi.fn(), errorMessage: (e: Error) => e.message }));

const index = (n: number, over: Partial<Instrument> = {}): Instrument => ({
  id: `idx-${n}`, symbol: `INDEX ${String(n).padStart(3, "0")}`, exchange: "NSE", segment: "IDX", name: `Index ${n}`, lot_size: 1, tick_size: "0.05", active: true, ...over,
});
const indices = Array.from({ length: 146 }, (_, n) => index(n + 1, n === 5 ? { symbol: "INDIA VIX", tradable: false } : {}));
const equity: Instrument = { id: "eq-1", symbol: "AARTIIND", exchange: "NSE", segment: "EQ", name: "Aarti", lot_size: 1, tick_size: "0.05", active: true };

beforeEach(() => {
  vi.mocked(apiRequest).mockImplementation(async (path: string) => (String(path).includes("segment=IDX") ? indices : [equity]));
});
afterEach(() => { cleanup(); vi.resetAllMocks(); });

describe("InstrumentPicker", () => {
  it("reaches every index through the Indices segment and labels the ones that are not tradable", async () => {
    render(<InstrumentPicker selected={null} onSelect={vi.fn()} />);
    await waitFor(() => expect(screen.getByRole("option", { name: "AARTIIND EQ" })).toBeTruthy());
    fireEvent.change(screen.getByRole("combobox", { name: "Instrument segment" }), { target: { value: "IDX" } });
    await waitFor(() => expect(within(screen.getByRole("combobox", { name: "Instrument" })).getAllByRole("option").length).toBe(146));
    expect(screen.getByRole("option", { name: "INDIA VIX IDX (not tradable)" })).toBeTruthy();
    expect(screen.getByRole("option", { name: "INDEX 146 IDX" })).toBeTruthy();
    const calls = vi.mocked(apiRequest).mock.calls;
    const url = String(calls[calls.length - 1][0]);
    expect(url).toContain("segment=IDX");
    expect(Number(new URLSearchParams(url.split("?")[1]).get("limit"))).toBeGreaterThanOrEqual(146);
  });
});
