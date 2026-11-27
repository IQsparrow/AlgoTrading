// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RiskLimitsForm } from "./RiskLimitsForm";
import { riskAmountInput, validateRiskLimits } from "../lib/paper";

afterEach(cleanup);
const profile = { max_order_qty: 10, max_notional: "999999999999.99", max_open_positions: 2, max_daily_loss: "5000.00", max_trade_loss: "0", version: 3 };

describe("Risk loss limits", () => {
  it("removes SQL trailing zeros without losing nonzero decimals", () => {
    expect(riskAmountInput("1000000.00000000")).toBe("1000000");
    expect(riskAmountInput("1234.56000000")).toBe("1234.56");
    expect(riskAmountInput("0.00000000")).toBe("0");
    expect(riskAmountInput("1.234")).toBe("1.234");
  });
  it("keeps decimal strings, zero per-trade limit, and optimistic version", () => {
    const save = vi.fn(); render(<RiskLimitsForm profile={profile} onSave={save} busy={false} />);
    expect((screen.getByLabelText("Max notional") as HTMLInputElement).value).toBe("999999999999.99");
    fireEvent.change(screen.getByLabelText("Max daily loss"), { target: { value: "1234.56" } });
    fireEvent.click(screen.getByText("Save risk limits"));
    expect(save).toHaveBeenCalledWith({ expected_version: 3, max_order_qty: 10, max_notional: "999999999999.99", max_open_positions: 2, max_trade_loss: "0", max_daily_loss: "1234.56" });
  });
  it("omits blank optional fields and rejects invalid amounts", () => {
    const base = { maxOrderQty: "10", maxNotional: "1000", maxOpenPositions: "2" };
    expect(validateRiskLimits({ ...base, maxTradeLoss: "", maxDailyLoss: "" })).toEqual({ ok: true, value: { max_order_qty: 10, max_notional: "1000", max_open_positions: 2 } });
    expect(validateRiskLimits({ ...base, maxTradeLoss: "-1" }).ok).toBe(false);
    expect(validateRiskLimits({ ...base, maxDailyLoss: "1.234" }).ok).toBe(false);
    expect(validateRiskLimits({ ...base, maxNotional: "1000000000000.01" }).ok).toBe(false);
  });
  it("disables saving while busy and shows validation failures", () => {
    const save = vi.fn(); const { rerender } = render(<RiskLimitsForm profile={profile} onSave={save} busy />);
    expect((screen.getByRole("button") as HTMLButtonElement).disabled).toBe(true);
    rerender(<RiskLimitsForm profile={profile} onSave={save} busy={false} />);
    fireEvent.change(screen.getByLabelText("Max loss per trade (at the stop)"), { target: { value: "bad" } });
    fireEvent.click(screen.getByText("Save risk limits")); expect(save).not.toHaveBeenCalled();
    expect(screen.getByRole("alert").textContent).toContain("non-negative amount");
  });
});