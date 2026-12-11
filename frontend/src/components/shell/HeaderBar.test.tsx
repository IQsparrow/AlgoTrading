// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { LiveStatus } from "../../api/connections";
import { HeaderBar } from "./HeaderBar";

vi.mock("../../api/fx", () => ({ getFxMarket: vi.fn(() => new Promise(() => undefined)) }));

const status = (session: LiveStatus["session"], feed: Partial<LiveStatus["feed"]> = {}): LiveStatus => ({
  broker_id: "flattrade", restart_needed: false, session,
  feed: { state: "CONNECTED", last_message_at: null, last_message_age_seconds: 2, stale: false, subscriptions: 1, last_error: "", ...feed },
  runner: { owns_lock: false, last_run_at: null, watching: 0, last_error: "", last_summary: {} },
  feed_limits: { stale_seconds: 10, quote_max_age_option_seconds: 10, quote_max_age_future_seconds: 10 },
});

function renderHeader(live: LiveStatus | null, onOpen = vi.fn()) {
  render(
    <HeaderBar market="india" menu="home" onMarket={vi.fn()} onMenu={vi.fn()} user={{ id: "u1", email: "owner@local", role: "owner" }}
      india={{ market: null, marketFailed: false, status: live, statusFailed: false }} connection={null} connectionsLoaded
      killSwitchOn={false} killSwitchBusy={false} onToggleKillSwitch={vi.fn()} onConnectionChanged={vi.fn()} bell={null} onOpen={onOpen} onSignOut={vi.fn()} />,
  );
  return onOpen;
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-12T05:00:00Z"));
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("Header session chip (India)", () => {
  it("connected: the session end in IST, and the feed chip with its reason", () => {
    const onOpen = renderHeader(status({ connected: true, issued_at: "2026-12-12T03:00:00Z", expires_at: "2026-12-12T18:00:00Z" }, { stale: true }));
    const chip = screen.getByText("Session until 23:30");
    expect(chip.closest("button")?.title).toBe("Flattrade session connected until 23:30 IST. Open the broker connection.");
    expect(screen.getByText(/Flattrade · Stale/).closest("button")?.title).toContain("Live feed: connected, no ticks.");
    fireEvent.click(chip);
    expect(onOpen).toHaveBeenCalledWith("connections");
  });

  it("not logged in today: one chip, no feed chip", () => {
    renderHeader(status({ connected: false, issued_at: null, expires_at: null }, { state: "NO_TOKEN" }));
    expect(screen.getByText("Not logged in today")).toBeTruthy();
    expect(screen.queryByText(/Flattrade ·/)).toBeNull();
  });

  it("expired, and the feed chip alone while the status is not known", () => {
    renderHeader(status({ connected: false, issued_at: null, expires_at: null }, { state: "TOKEN_EXPIRED" }));
    expect(screen.getByText("Session expired")).toBeTruthy();
    cleanup();
    renderHeader(null);
    expect(screen.getByText("Checking feed...")).toBeTruthy();
    expect(screen.queryByText(/Session/)).toBeNull();
  });
});
