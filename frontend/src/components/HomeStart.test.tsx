// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ForexHome, IndiaHome } from "../api/home";
import * as strategies from "../api/strategies";
import { homeStartKey, startSteps } from "../lib/homeStart";
import { HomeStart } from "./HomeStart";

vi.mock("../api/strategies", () => ({ listStrategies: vi.fn() }));

const INDIA: IndiaHome = {
  market: "india", as_of: "", currency: "INR", accounts: 1, approvals_waiting: 0,
  tiles: { equity: "100000.00", closed_today: "0.00", open_positions: 0, running: 0 },
  curve: { basis: "closed_trades", points: [] }, automation: [],
};
const FOREX: ForexHome = {
  market: "forex", as_of: "", currency: "USD", connection_id: null, connected: false, is_demo: null, approvals_waiting: 0,
  tiles: { balance: null, equity: null, today: null, open_positions: 0, floating: null, running: 0 },
  curve: { basis: "deals", points: [] }, automation: [],
};

beforeEach(() => {
  window.localStorage.clear();
  vi.clearAllMocks();
  vi.mocked(strategies.listStrategies).mockResolvedValue([]);
});
afterEach(cleanup);

describe("HomeStart", () => {
  it("lists the first steps and opens the one that is clicked", async () => {
    const onGo = vi.fn();
    render(<HomeStart summary={INDIA} userId="u1" onGo={onGo} />);
    const steps = within(screen.getByRole("region", { name: "Get started" })).getAllByRole("listitem");
    expect(steps.map((li) => within(li).getByText(/./, { selector: "strong" }).textContent)).toEqual(
      ["Build a strategy", "Test it on past data", "Run it on paper", "Connect your broker"]);
    fireEvent.click(screen.getByRole("button", { name: "Open Strategies" }));
    expect(onGo).toHaveBeenCalledWith("strategies");
    fireEvent.click(screen.getByRole("button", { name: "Open Backtests" }));
    expect(onGo).toHaveBeenCalledWith("backtests");
  });

  it("ticks a step that is already done and points at the next one", async () => {
    vi.mocked(strategies.listStrategies).mockResolvedValue([{ id: "s1" }] as never);
    render(<HomeStart summary={INDIA} userId="u1" onGo={vi.fn()} />);
    await waitFor(() => expect(screen.getByText("(done)")).toBeTruthy());
    expect(screen.getByRole("button", { name: "Open Backtests" }).className).toContain("ui-button-primary");
  });

  it("starts Forex with the demo account connection", () => {
    expect(startSteps(FOREX, 0)[0]).toMatchObject({ target: "connections", done: false });
    expect(startSteps({ ...FOREX, connection_id: "c1" }, 0)[0].done).toBe(true);
  });

  it("is not shown once something is set up to run", () => {
    render(<HomeStart summary={{ ...INDIA, automation: [{ id: "d1", name: "A", symbol: "NIFTY", where: "Paper 1", mode: "paper-live", status: "stopped", has_position: false }] }} userId="u1" onGo={vi.fn()} />);
    expect(screen.queryByRole("region", { name: "Get started" })).toBeNull();
    expect(strategies.listStrategies).not.toHaveBeenCalled();
  });

  it("stays hidden for this user and market after Hide", () => {
    const { unmount } = render(<HomeStart summary={INDIA} userId="u1" onGo={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Hide" }));
    expect(screen.queryByRole("region", { name: "Get started" })).toBeNull();
    expect(window.localStorage.getItem(homeStartKey("u1", "india"))).toBe("hidden");
    unmount();
    render(<HomeStart summary={INDIA} userId="u1" onGo={vi.fn()} />);
    expect(screen.queryByRole("region", { name: "Get started" })).toBeNull();
    cleanup();
    render(<HomeStart summary={FOREX} userId="u1" onGo={vi.fn()} />);
    expect(screen.getByRole("region", { name: "Get started" })).toBeTruthy();
  });
});
