import { describe, expect, it } from "vitest";
import type { PaperStepResult, ReconcileReport } from "../api/types";
import {
  describeInstrument,
  reconcileLabel,
  sessionStartIso,
  stepSummary,
  validateCapital,
  validateSlippage,
} from "./paper";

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

describe("describeInstrument", () => {
  const option = {
    symbol: "NIFTY-OPT-2026-12-31-24000-CE",
    segment: "OPT",
    expiry: "2026-12-31",
    strike: "24000",
    option_type: "CE",
  };

  it("reads an option as underlying, expiry, strike and right", () => {
    expect(describeInstrument(option, "id-1")).toBe("NIFTY 31 Dec 2026 24000 CE");
    expect(describeInstrument({ ...option, option_type: "PE", expiry: "2027-01-07" }, "id-1")).toBe(
      "NIFTY 7 Jan 2027 24000 PE",
    );
  });

  it("keeps a decimal strike as sent", () => {
    expect(describeInstrument({ ...option, strike: "24000.5" }, "id-1")).toBe(
      "NIFTY 31 Dec 2026 24000.5 CE",
    );
  });

  it("shows the symbol for a future or an equity", () => {
    const future = {
      symbol: "NIFTY-FUT-2026-12-31",
      segment: "FUT",
      expiry: "2026-12-31",
      strike: null,
      option_type: null,
    };
    expect(describeInstrument(future, "id-2")).toBe("NIFTY-FUT-2026-12-31");
    const equity = { symbol: "RELIANCE", segment: "EQ", expiry: null, strike: null, option_type: null };
    expect(describeInstrument(equity, "id-3")).toBe("RELIANCE");
  });

  it("falls back to the symbol when an option row lacks its strike or right", () => {
    expect(describeInstrument({ ...option, strike: null }, "id-4")).toBe(option.symbol);
  });

  it("shows the ID only when the server sent no instrument", () => {
    expect(describeInstrument(null, "id-5")).toBe("id-5");
    expect(describeInstrument(undefined, "id-6")).toBe("id-6");
  });

  it("does not drop an expiry it cannot parse", () => {
    expect(describeInstrument({ ...option, expiry: "soon" }, "id-7")).toBe("NIFTY soon 24000 CE");
  });
});
