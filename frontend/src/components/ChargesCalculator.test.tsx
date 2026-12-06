// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { getRatesFull } from "../api/rates";
import { ChargesCalculator } from "./ChargesCalculator";

vi.mock("../api/rates", () => ({ getRatesFull: vi.fn() }));
afterEach(() => { cleanup(); vi.resetAllMocks(); });

describe("ChargesCalculator", () => {
  it("says why the rates could not be loaded and offers a retry, instead of an empty form result", async () => {
    vi.mocked(getRatesFull).mockRejectedValue(new Error("down"));
    render(<ChargesCalculator />);
    expect(await screen.findByText(/Could not load the rates/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
    expect((screen.getByRole("button", { name: "Calculate charges" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("asks for valid inputs before calculating", async () => {
    vi.mocked(getRatesFull).mockResolvedValue({ values: {}, version: 1, label: "x", as_of: "2026-01-01", status: "REVIEWED" } as never);
    render(<ChargesCalculator />);
    await waitFor(() => expect((screen.getByRole("button", { name: "Calculate charges" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole("button", { name: "Calculate charges" }));
    expect(screen.queryByRole("table", { name: "Charges" })).toBeNull();
  });
});