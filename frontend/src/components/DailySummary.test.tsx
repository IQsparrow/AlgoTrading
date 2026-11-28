// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as paper from "../api/paper";
import type { DailySummaryAccount } from "../api/types";
import { DailySummary } from "./DailySummary";

vi.mock("../api/paper", () => ({ getDailySummary: vi.fn() }));

const account = (over: Partial<DailySummaryAccount>): DailySummaryAccount => ({
  account_id: "a1", account_name: "Main paper", day: "2026-11-27", mode: "paper-live", trades: 3, wins: 2, losses: 1,
  gross_pnl: "100.10", costs: "10.05", realized_pnl: "90.05", unrealized_pnl: null, open_positions: 0, max_drawdown: "5.00",
  risk_events: [{ rule: "FEED_HALT", decision: "BLOCK", count: 2 }], data_gaps: [{ ts: "2026-11-27T04:00:00Z", reason: "No bars 09:20" }], ...over,
});

beforeEach(() => {
  vi.mocked(paper.getDailySummary).mockResolvedValue({ day: "2026-11-27", mode: "paper-live", accounts: [
    account({}), account({ account_id: "a2", account_name: "Second", trades: 1, wins: 0, losses: 1, gross_pnl: "-20.10", costs: "1.45", realized_pnl: "-21.55", risk_events: [], data_gaps: [] }),
  ] });
});
afterEach(() => { cleanup(); vi.resetAllMocks(); });

describe("Daily summary", () => {
  it("shows KPIs summed exactly across accounts, the table and data gaps", async () => {
    render(<DailySummary />);
    const table = await screen.findByRole("region", { name: "Daily summary" });
    expect(within(table).getByText("Main paper")).toBeTruthy();
    expect(within(table).getByText("Feed halt x2")).toBeTruthy();
    expect(within(table).getByText("none")).toBeTruthy();
    expect(screen.getByText("+68.50")).toBeTruthy(); // 90.05 - 21.55
    expect(screen.getByText("+80.00")).toBeTruthy(); // 100.10 - 20.10
    expect(screen.getByText("11.50")).toBeTruthy(); // 10.05 + 1.45
    expect(screen.getByText("4")).toBeTruthy();
    expect(screen.getByText("Data gaps: Main paper")).toBeTruthy();
    expect(within(table).getAllByText("--").length).toBe(2); // past day: unrealized unknown, not zero
  });

  it("shows an empty state, an error with Retry, and refetches on a mode change", async () => {
    vi.mocked(paper.getDailySummary).mockResolvedValueOnce({ day: "2026-11-27", mode: "paper-live", accounts: [] });
    render(<DailySummary />);
    expect(await screen.findByText(/No account has a live-paper deployment/)).toBeTruthy();
    vi.mocked(paper.getDailySummary).mockRejectedValueOnce(new Error("summary failed"));
    fireEvent.change(screen.getByLabelText("Show"), { target: { value: "all" } });
    expect(await screen.findByText("summary failed")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Main paper", { selector: "td" })).toBeTruthy();
    expect(vi.mocked(paper.getDailySummary).mock.lastCall?.[1]).toBe("all");
  });
});
