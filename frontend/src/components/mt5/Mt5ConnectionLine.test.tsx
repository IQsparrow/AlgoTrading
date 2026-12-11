// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { Mt5Connection } from "../../api/mt5";
import { Mt5ConnectionLine } from "./Mt5ConnectionLine";

afterEach(cleanup);

const base = { id: "c1", label: "Demo", state: "never_seen", is_demo: null, account: null, last_seen_at: null } as unknown as Mt5Connection;

describe("Mt5ConnectionLine", () => {
  it("before the bridge ever checks in shows one waiting line, not empty facts", () => {
    render(<Mt5ConnectionLine connection={base} />);
    expect(screen.getByText(/Waiting for the bridge to check in/)).toBeTruthy();
    expect(screen.queryByText(/Account not reported yet/)).toBeNull();
    expect(screen.queryByText(/Last seen/)).toBeNull();
  });

  it("once seen shows the account facts and the DEMO badge", () => {
    const seen = { ...base, state: "online", is_demo: true, last_seen_at: "2026-12-12T10:00:00Z",
      account: { login: "7773", server: "Demo6", currency: "USD", leverage: 500 } } as unknown as Mt5Connection;
    render(<Mt5ConnectionLine connection={seen} />);
    expect(screen.getByText("DEMO")).toBeTruthy();
    expect(screen.getByText(/7773 · Demo6 · USD · 1:500/)).toBeTruthy();
    expect(screen.getByText(/Last seen/)).toBeTruthy();
  });
});
