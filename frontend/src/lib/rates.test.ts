import { describe, expect, it } from "vitest";
import type { RateField, RateValues } from "../api/rates";
import { fieldPath, formFromValues, formProblems, inForceBanner, percentHint, rateProblem, valuesFromForm } from "./rates";

const fields: RateField[] = [
  { key: "gst", label: "GST", kind: "fraction", group: "fno" },
  { key: "brokerage_flat_inr", label: "Brokerage", kind: "amount", group: "fno" },
  { key: "gst_rate", label: "Equity GST", kind: "fraction", group: "equity_intraday" },
  { key: "margin_pct", label: "Margin", kind: "fraction_map", group: "margin" },
];
const builtin: RateValues = { gst: "0.18", brokerage_flat_inr: "20", equity_intraday: { gst_rate: "0.18" }, margin_pct: { NIFTY: "0.10", DEFAULT: "0.15" } };

describe("rate form mapping", () => {
  it("flattens values, prefixing equity keys, and lists margin rows", () => {
    const form = formFromValues(builtin, fields);
    expect(form.flat).toEqual({ gst: "0.18", brokerage_flat_inr: "20", "equity_intraday.gst_rate": "0.18" });
    expect(form.margin).toEqual([{ name: "NIFTY", value: "0.10" }, { name: "DEFAULT", value: "0.15" }]);
    expect(fieldPath(fields[2]!)).toBe("equity_intraday.gst_rate");
  });

  it("sends nothing when nothing differs from the built-in values", () => {
    expect(valuesFromForm(formFromValues(builtin, fields), builtin, fields)).toEqual({});
  });

  it("sends only changed values, strings, in the nested shape", () => {
    const form = formFromValues(builtin, fields);
    form.flat.gst = " 0.19 ";
    form.flat["equity_intraday.gst_rate"] = "0.2";
    expect(valuesFromForm(form, builtin, fields)).toEqual({ gst: "0.19", equity_intraday: { gst_rate: "0.2" } });
  });

  it("sends the whole margin map when any row changes, or a row is added", () => {
    const form = formFromValues(builtin, fields);
    form.margin = [...form.margin, { name: "FINNIFTY", value: "0.11" }];
    expect(valuesFromForm(form, builtin, fields)).toEqual({ margin_pct: { NIFTY: "0.10", DEFAULT: "0.15", FINNIFTY: "0.11" } });
  });

  it("treats 0.10 and 0.1 as different text, so an edit is never swallowed", () => {
    const form = formFromValues(builtin, fields);
    form.flat.gst = "0.180";
    expect(valuesFromForm(form, builtin, fields)).toEqual({ gst: "0.180" });
  });
});

describe("validation", () => {
  it("accepts plain non-negative decimals and rejects the rest", () => {
    expect(rateProblem("fraction", "0.0003")).toBeNull();
    expect(rateProblem("amount", "20")).toBeNull();
    for (const bad of ["", "abc", "-1", "1e-4", ".5", "0,5"]) expect(rateProblem("amount", bad)).not.toBeNull();
  });
  it("rejects a fraction above 1 but allows a large amount", () => {
    expect(rateProblem("fraction", "1.5")).toBe("A fraction cannot be more than 1.");
    expect(rateProblem("amount", "250")).toBeNull();
  });
  it("requires a DEFAULT margin row and flags duplicates and empty names", () => {
    const form = formFromValues(builtin, fields);
    expect(formProblems(form, fields)).toEqual({});
    form.margin = [{ name: "NIFTY", value: "0.1" }, { name: "NIFTY", value: "0.1" }, { name: "", value: "0.1" }];
    expect(formProblems(form, fields)).toEqual({ "margin.1": "This underlying is listed twice.", "margin.2": "Enter an underlying name.", margin: "A DEFAULT row is required." });
  });
});

describe("display", () => {
  it("shows a fraction as a percent from the string, no float math", () => {
    expect(percentHint("0.0003")).toBe("0.0300%");
    expect(percentHint("0.18")).toBe("18.0000%");
    expect(percentHint("abc")).toBe("");
  });
  it("describes built-in and owner rate sets", () => {
    const meta = { rate_set: null, rates_as_of: "2026-04-01", status: "RATES_TO_REVIEW", caveat: "Placeholders." };
    expect(inForceBanner(meta)).toMatchObject({ title: "Built-in placeholder rates", tone: "warn", text: "Placeholders." });
    expect(inForceBanner({ ...meta, rate_set: { version: 3, label: "April" }, status: "REVIEWED" })).toMatchObject({ title: "Rate set v3 — April", tone: "info" });
  });
});
