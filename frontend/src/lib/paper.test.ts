import { describe, expect, it } from "vitest";
import type { PaperDeployment, PaperStepResult, ReconcileReport } from "../api/types";
import {
  deploymentStatus,
  pnlTone,
  reconcileLabel,
  sessionStartIso,
  stepSummary,
  validateCapital,
  validateSlippage,
} from "./paper";

function deployment(overrides: Partial<PaperDeployment> = {}): PaperDeployment {
  return {
    id: "d1",
    account_id: "a1",
    strategy_version_id: "v1",
    instrument_id: "i1",
    mode: "PAPER",
    timeframe: "15m",
    from_ts: "2026-01-05T03:45:00+00:00",
    slippage_bps: "5",
    cost_model_id: "IN_EQUITY_INTRADAY_V1",
    enabled: true,
    cursor_ts: null,
    pending: null,
    has_position: false,
    data_halt_ts: null,
    blocked_days: [],
    realized_by_day: {},
    created_at: "2026-01-05T03:40:00+00:00",
    ...overrides,
  };
}

describe("sessionStartIso", () => {
  it("builds the IST session open for a date", () => {
    expect(sessionStartIso("2026-01-05")).toEqual({ ok: true, value: "2026-01-05T09:15:00+05:30" });
  });

  it("rejects a malformed or impossible date", () => {
    expect(sessionStartIso("05-01-2026").ok).toBe(false);
    expect(sessionStartIso("2026-02-30").ok).toBe(false);
    expect(sessionStartIso("").ok).toBe(false);
  });
});

describe("input validation mirrors the API", () => {
  it("accepts capital with up to 2 decimals", () => {
    expect(validateCapital("100000")).toBeNull();
    expect(validateCapital("1234.56")).toBeNull();
    expect(validateCapital("1234.567")).not.toBeNull();
    expect(validateCapital("-5")).not.toBeNull();
  });

  it("accepts slippage in basis points with up to 4 decimals", () => {
    expect(validateSlippage("5")).toBeNull();
    expect(validateSlippage("2.5000")).toBeNull();
    expect(validateSlippage("2.50001")).not.toBeNull();
    expect(validateSlippage("")).not.toBeNull();
  });
});

describe("deploymentStatus", () => {
  it("shows pause before any other state", () => {
    expect(deploymentStatus(deployment({ enabled: false, has_position: true }))).toBe("Paused");
  });

  it("shows an open position", () => {
    expect(deploymentStatus(deployment({ has_position: true }))).toBe("In position");
  });

  it("shows a recorded data halt as history, not as a live state", () => {
    expect(deploymentStatus(deployment({ data_halt_ts: "2026-01-06T04:00:00+00:00" }))).toBe("Data halt recorded");
  });

  it("is flat by default", () => {
    expect(deploymentStatus(deployment())).toBe("Flat");
  });
});

describe("pnlTone", () => {
  it("classifies signs from the decimal text", () => {
    expect(pnlTone("98.00")).toBe("up");
    expect(pnlTone("-12.50")).toBe("down");
    expect(pnlTone("0.00")).toBe("flat");
  });
});

describe("reconcileLabel", () => {
  const base: ReconcileReport = {
    status: "OK",
    checks: [{ name: "cash_matches_executions", ok: true, detail: "" }],
    positions: [],
    cash: { ledger: "100098.00", expected: "100098.00" },
  };

  it("reports a clean reconciliation", () => {
    expect(reconcileLabel(base).ok).toBe(true);
  });

  it("names every failed check on a mismatch", () => {
    const report: ReconcileReport = {
      ...base,
      status: "MISMATCH",
      checks: [
        { name: "ledger_chain", ok: false, detail: "" },
        { name: "cash_matches_executions", ok: true, detail: "" },
        { name: "positions_match_executions", ok: false, detail: "" },
      ],
    };
    const label = reconcileLabel(report);
    expect(label.ok).toBe(false);
    expect(label.text).toBe("Mismatch: ledger_chain, positions_match_executions");
  });
});

describe("stepSummary", () => {
  const result: PaperStepResult = {
    deployment_id: "d1",
    bars_available: 75,
    bars_used: 75,
    processed: 73,
    cursor_ts: "2026-01-07T04:00:00+00:00",
    filled: 4,
    rejected: 0,
    blocked: 2,
    order_ids: [],
    data_halted_at: null,
    cash: "100000.00",
  };

  it("summarises a step", () => {
    expect(stepSummary(result)).toBe("73 bars processed, 4 filled, 0 rejected, 2 blocked.");
  });

  it("adds the halt notice when data quality stopped the run", () => {
    expect(stepSummary({ ...result, data_halted_at: "2026-01-06T04:00:00+00:00" })).toContain("Data quality halt");
  });
});
