// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AuthUser } from "../../api/auth";
import { TopBar } from "./TopBar";

vi.mock("../../api/fx", () => ({ getFxMarket: vi.fn(() => new Promise(() => undefined)) }));

afterEach(cleanup);

const owner = { id: "u1", email: "owner@local", role: "owner" } as unknown as AuthUser;

function bar(over: Partial<Parameters<typeof TopBar>[0]> = {}) {
  const props = {
    title: "Chart", user: owner, market: null, marketFailed: true, status: null, statusFailed: true,
    killSwitchOn: false, killSwitchBusy: false, onToggleKillSwitch: vi.fn(), onOpenMenu: vi.fn(), onOpen: vi.fn(), onSignOut: vi.fn(), ...over,
  };
  render(<TopBar {...props} />);
  return props;
}

describe("Top bar on a phone", () => {
  it("keeps menu, title, mode badge and kill switch as direct, tappable controls", () => {
    const props = bar();
    expect(screen.getByRole("button", { name: "Open menu" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Chart" })).toBeTruthy();
    expect(screen.getByText("PAPER")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Kill switch" }));
    expect(props.onToggleKillSwitch).toHaveBeenCalledTimes(1);
  });

  it("puts the IST clock and the market status in the user menu", () => {
    bar();
    expect(screen.queryByRole("menu")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Owner/ }));
    const menu = screen.getByRole("menu");
    expect(within(menu).getByText(/IST$/)).toBeTruthy();
    expect(within(menu).getByText("Market status unavailable")).toBeTruthy();
    expect(within(menu).getByRole("menuitem", { name: "Account" })).toBeTruthy();
  });

  it("shows the Forex status in that menu on a Forex screen", () => {
    bar({ globalSim: true });
    fireEvent.click(screen.getByRole("button", { name: /Owner/ }));
    expect(within(screen.getByRole("menu")).getByText("Forex ...")).toBeTruthy();
  });
});
