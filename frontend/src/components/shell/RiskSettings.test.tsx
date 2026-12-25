// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as paper from "../../api/paper";
import { RiskSettings } from "./RiskSettings";

vi.mock("../../api/paper", () => ({ getAccount: vi.fn(), listAccounts: vi.fn(), setKillSwitch: vi.fn(), updateRiskProfile: vi.fn() }));
vi.mock("../../api/mt5", () => ({ listMt5Connections: vi.fn().mockResolvedValue({ items: [] }) }));
vi.mock("../mt5/useMt5Orders", () => ({ useMt5Risk: () => ({ risk: null, error: "", save: vi.fn() }) }));
vi.mock("../mt5/Mt5RiskPanel", () => ({ Mt5RiskPanel: () => <div>mt5 panel</div> }));

const view = { id: "a1", name: "Main paper", mode: "paper", base_currency: "INR", capital: "100000", cash: "1", equity: "1", realized_pnl: "0",
  kill_switch: false, created_at: "", positions: [],
  risk_profile: { max_order_qty: 10, max_notional: "1000000", max_open_positions: 3, max_daily_loss: "5000", max_trade_loss: "0", version: 1 } };

beforeEach(() => {
  vi.mocked(paper.listAccounts).mockResolvedValue([{ id: "a1", name: "Main paper", mode: "paper", base_currency: "INR", capital: "100000", created_at: "" }]);
  vi.mocked(paper.getAccount).mockResolvedValue(view as never);
  vi.mocked(paper.setKillSwitch).mockResolvedValue(undefined as never);
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("Settings > Risk limits, account kill switch", () => {
  it("turns the account switch on only after the confirmation, through the account API", async () => {
    render(<RiskSettings userId="u1" market="india" />);
    fireEvent.click(await screen.findByRole("button", { name: "Account kill switch" }));
    expect(paper.setKillSwitch).not.toHaveBeenCalled();
    fireEvent.click(await screen.findByRole("button", { name: /^(Turn|Confirm|Yes)/ }));
    await waitFor(() => expect(paper.setKillSwitch).toHaveBeenCalledWith("a1", true));
  });
});