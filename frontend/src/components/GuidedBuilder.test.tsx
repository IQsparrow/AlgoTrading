// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { GuidedBuilder } from "./GuidedBuilder";

afterEach(cleanup);
const press = (name: RegExp) => fireEvent.click(screen.getByRole("button", { name }));

describe("GuidedBuilder", () => {
  it("creates a named strategy from the choices", () => {
    const onCreate = vi.fn();
    render(<GuidedBuilder onCreate={onCreate} onOpenInForm={vi.fn()} />);
    expect((screen.getByRole("button", { name: "Create and save" }) as HTMLButtonElement).disabled).toBe(true);
    press(/^Option premium breakout/);
    fireEvent.change(screen.getByLabelText("Rise needed"), { target: { value: "15" } });
    fireEvent.change(screen.getByLabelText("Strategy name"), { target: { value: "My breakout" } });
    expect(screen.getByText(/rises 15 points above its 09:45 premium/)).toBeTruthy();
    press(/^Create and save$/);
    expect(onCreate).toHaveBeenCalledWith("My breakout", expect.objectContaining({
      dsl_schema_version: "1.8", premium_breakout: expect.objectContaining({ rise: { method: "points", value: "15" } }),
    }));
  });

  it("offers nothing Indian on the Forex side: no market step, no option, lots as the size", () => {
    const onCreate = vi.fn();
    render(<GuidedBuilder forex onCreate={onCreate} onOpenInForm={vi.fn()} />);
    expect(screen.queryByText(/What do you want to trade/)).toBeNull();
    expect(screen.queryByText(/option|futures|stock|premium/i)).toBeNull();
    expect(screen.getAllByRole("heading").map((h) => h.textContent)).toEqual([
      "1. When should it enter?", "2. At what times?", "3. How much, and when to stop?", "Your strategy "]);
    expect(screen.getByLabelText("Lots per trade")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Strategy name"), { target: { value: "Euro" } });
    press(/^Create and save$/);
    expect(onCreate).toHaveBeenCalledWith("Euro", expect.objectContaining({ context: expect.objectContaining({ market_sessions: ["london", "new_york"] }) }));
  });

  it("does not offer Forex on the Indian side", () => {
    render(<GuidedBuilder onCreate={vi.fn()} onOpenInForm={vi.fn()} />);
    expect(screen.queryByRole("button", { name: /Forex/ })).toBeNull();
    expect(screen.getByRole("button", { name: /^Option spread/ })).toBeTruthy();
  });

  it("keeps the name when another market is picked", () => {
    render(<GuidedBuilder onCreate={vi.fn()} onOpenInForm={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Strategy name"), { target: { value: "Keep me" } });
    press(/^Futures/);
    expect((screen.getByLabelText("Strategy name") as HTMLInputElement).value).toBe("Keep me");
  });

  it("stops at a wrong value and says why", () => {
    render(<GuidedBuilder onCreate={vi.fn()} onOpenInForm={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Stop loss %"), { target: { value: "0" } });
    expect(screen.getByRole("alert").textContent).toContain("Stop must be a number above 0");
    expect((screen.getByRole("button", { name: "Open in the form first" }) as HTMLButtonElement).disabled).toBe(true);
  });
});
