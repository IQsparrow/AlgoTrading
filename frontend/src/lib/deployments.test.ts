import { describe, expect, it } from "vitest";
import type { PaperDeployment } from "../api/types";
import { ApiError } from "../api/client";
import { duplicateDeploymentId, dayRealized, deploymentPayload, istDay, signalSourceLabel } from "./deployments";
import { sumDecimalStrings } from "./format";

describe("Exact deployment P&L", () => {
  it("sums large positive, negative, fractional and zero values without rounding", () => {
    expect(sumDecimalStrings(["9007199254740993.11", "-9007199254740993.00", "-0.01"])).toBe("0.10");
    expect(sumDecimalStrings(["1e-3", "-0.0005"])).toBe("0.0005");
    expect(sumDecimalStrings([])).toBe("0");
    expect(sumDecimalStrings(["bad"])).toBeNull();
  });
  it("uses the selected IST day, not cumulative realized P&L", () => {
    expect(istDay(new Date("2026-11-27T18:45:00Z"))).toBe("2026-11-28");
    const deployments = [
      { realized_by_day: { "2026-11-28": "12.34", "2026-11-27": "100" } },
      { realized_by_day: { "2026-11-28": "-2.01" } },
    ] as unknown as PaperDeployment[];
    expect(dayRealized(deployments, "2026-11-28")).toBe("10.33");
  });
});

describe("New deployment contract", () => {
  const draft = { accountId: "a1", versionId: "v1", instrumentId: "i1", date: "2026-11-27", slippage: "5", contractMode: "specific", mode: "paper" as const, lots: "", signalSource: "rules" as const };
  it("sends both signal sources, paper/live separation, and optional lots", () => {
    expect(deploymentPayload(draft)).toMatchObject({ ok: true, value: { signal_source: "rules", mode: "paper", from_ts: "2026-11-27T09:15:00+05:30" } });
    expect(deploymentPayload({ ...draft, signalSource: "external", mode: "paper-live", lots: "2" })).toMatchObject({ ok: true, value: { signal_source: "external", mode: "paper-live", lots: 2 } });
    expect(signalSourceLabel("external")).toBe("Outside signals");
    expect(signalSourceLabel(undefined)).toBe("Rules");
  });
  it("rejects invalid lots, dates and missing required selections", () => {
    expect(deploymentPayload({ ...draft, lots: "1.5" }).ok).toBe(false);
    expect(deploymentPayload({ ...draft, lots: "0" }).ok).toBe(false);
    expect(deploymentPayload({ ...draft, date: "2026-02-30" }).ok).toBe(false);
    expect(deploymentPayload({ ...draft, instrumentId: "" }).ok).toBe(false);
  });
});
describe("duplicateDeploymentId", () => {
  it("returns the existing deployment's id only for DUPLICATE_DEPLOYMENT", () => {
    expect(duplicateDeploymentId(new ApiError(422, "DUPLICATE_DEPLOYMENT", "x", { deployment_id: "d9" }))).toBe("d9");
    expect(duplicateDeploymentId(new ApiError(422, "DUPLICATE_DEPLOYMENT", "x", {}))).toBeNull();
    expect(duplicateDeploymentId(new ApiError(422, "DUPLICATE_DEPLOYMENT", "x"))).toBeNull();
    expect(duplicateDeploymentId(new ApiError(422, "VALIDATION_ERROR", "x", { deployment_id: "d9" }))).toBeNull();
    expect(duplicateDeploymentId(new Error("x"))).toBeNull();
  });
});
