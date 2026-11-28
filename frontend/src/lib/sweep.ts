import type { SweepParameterInput, SweepRow, SweepValue } from "../api/sweeps";
import type { PremiumSource, StrategyDsl } from "../api/types";
import { setIn, type Path } from "./strategyForm";

/** Pure helpers for the parameter sweep screen (B-28, D108). Values are text or whole numbers; never a float. */

export const MAX_PARAMETERS = 3;
export const MAX_VALUES = 10;
export const MAX_COMBINATIONS = 100;
export const DEFAULT_HOLDOUT_PERCENT = 30;

const INDICATOR_ID = /^[a-z][a-z0-9_]{0,31}$/;
const PARAM_NAME = /^[a-z_]{1,32}$/;
const NUMBER = /^-?\d{1,12}(\.\d{1,8})?$/;
const RISK_VALUES: [string, string][] = [
  ["position_sizing", "Position size"],
  ["stop_loss", "Stop loss"],
  ["target", "Target"],
  ["trailing_stop", "Trailing stop"],
];
const RULE_SECTIONS: [string, string][] = [
  ["entry", "Entry"],
  ["exit", "Exit"],
  ["short_entry", "Short entry"],
  ["short_exit", "Short exit"],
];

export interface SweepableParam {
  path: string;
  label: string;
  stored: string;
  /** Indicator settings take whole numbers; everything else takes plain decimals sent as text. */
  whole: boolean;
}

const isScalar = (v: unknown): v is string | number => typeof v === "string" || (typeof v === "number" && Number.isFinite(v));
const asRecord = (v: unknown): Record<string, unknown> | null => (v !== null && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null);

function ruleConsts(node: unknown, prefix: string, label: string, out: SweepableParam[]): void {
  const group = asRecord(node);
  const conditions = group?.conditions;
  if (!Array.isArray(conditions)) return;
  conditions.slice(0, 100).forEach((condition, i) => {
    const path = `${prefix}.conditions[${i}]`;
    const entry = asRecord(condition);
    if (!entry) return;
    for (const side of ["left", "right"] as const) {
      const operand = asRecord(entry[side]);
      if (operand && isScalar(operand.const)) {
        out.push({ path: `${path}.${side}.const`, label: `${label} rule ${i + 1}, ${side} value`, stored: String(operand.const), whole: false });
      }
    }
    ruleConsts(entry, path, label, out);
  });
}

/** The values of a saved rule document a sweep may change, with what is stored now. */
export function sweepableParams(dsl: unknown): SweepableParam[] {
  const doc = asRecord(dsl);
  if (!doc) return [];
  const out: SweepableParam[] = [];
  const indicators = Array.isArray(doc.indicators) ? doc.indicators : [];
  for (const spec of indicators) {
    const item = asRecord(spec);
    const params = asRecord(item?.params);
    if (!item || !params || typeof item.id !== "string" || !INDICATOR_ID.test(item.id)) continue;
    for (const [name, value] of Object.entries(params)) {
      if (PARAM_NAME.test(name) && typeof value === "number" && Number.isInteger(value)) {
        out.push({ path: `indicators.${item.id}.params.${name}`, label: `${item.id} ${name.replace(/_/g, " ")}`, stored: String(value), whole: true });
      }
    }
  }
  const risk = asRecord(doc.risk);
  if (risk) {
    for (const [key, label] of RISK_VALUES) {
      const value = asRecord(risk[key])?.value;
      if (isScalar(value)) out.push({ path: `risk.${key}.value`, label, stored: String(value), whole: false });
    }
    if (isScalar(risk.max_risk_per_trade)) out.push({ path: "risk.max_risk_per_trade", label: "Max risk per trade", stored: String(risk.max_risk_per_trade), whole: false });
    if (isScalar(risk.max_daily_loss)) out.push({ path: "risk.max_daily_loss", label: "Max daily loss", stored: String(risk.max_daily_loss), whole: false });
  }
  for (const [key, label] of RULE_SECTIONS) ruleConsts(doc[key], key, label, out);
  return out;
}

export type ParsedValues = { ok: true; values: SweepValue[] } | { ok: false; error: string };

const SCALE = 8;

/** A plain number as scaled integer text units; null when it is not a plain number. */
function toUnits(text: string): bigint | null {
  if (!NUMBER.test(text)) return null;
  const negative = text.startsWith("-");
  const [whole = "0", fraction = ""] = text.replace("-", "").split(".");
  const units = BigInt(whole + fraction.padEnd(SCALE, "0"));
  return negative ? -units : units;
}

function fromUnits(units: bigint): string {
  const negative = units < 0n;
  const digits = (negative ? -units : units).toString().padStart(SCALE + 1, "0");
  const whole = digits.slice(0, -SCALE);
  const fraction = digits.slice(-SCALE).replace(/0+$/, "");
  return `${negative && (whole !== "0" || fraction !== "") ? "-" : ""}${whole}${fraction ? `.${fraction}` : ""}`;
}

/** The value as the API takes it: a whole number, or the plain decimal text. */
function asValue(units: bigint, whole: boolean): SweepValue {
  return whole ? Number(units / 10n ** BigInt(SCALE)) : fromUnits(units);
}

/** A comma or space separated list. Repeats ("1" and "1.0") are refused, as the API does. */
export function parseValues(text: string, whole: boolean): ParsedValues {
  const parts = text.split(/[,\s]+/).filter((p) => p !== "");
  if (parts.length === 0) return { ok: false, error: "Enter at least one value." };
  if (parts.length > MAX_VALUES) return { ok: false, error: `Use at most ${MAX_VALUES} values.` };
  const seen = new Set<bigint>();
  const values: SweepValue[] = [];
  for (const part of parts) {
    const units = toUnits(part);
    if (units === null) return { ok: false, error: `"${part}" is not a plain number such as 2 or 1.5.` };
    if (whole && units % 10n ** BigInt(SCALE) !== 0n) return { ok: false, error: `"${part}": an indicator setting takes whole numbers.` };
    if (seen.has(units)) return { ok: false, error: `"${part}" is repeated.` };
    seen.add(units);
    values.push(asValue(units, whole));
  }
  return { ok: true, values };
}

/** From, to and step (inclusive) expanded to at most MAX_VALUES values with exact decimal steps. */
export function expandRange(from: string, to: string, step: string, whole: boolean): ParsedValues {
  const start = toUnits(from.trim());
  const end = toUnits(to.trim());
  const by = toUnits(step.trim());
  if (start === null || end === null || by === null) return { ok: false, error: "From, to and step must be plain numbers." };
  if (by <= 0n) return { ok: false, error: "Step must be greater than 0." };
  if (end < start) return { ok: false, error: "To must not be below From." };
  if ((end - start) / by + 1n > BigInt(MAX_VALUES)) return { ok: false, error: `That range has more than ${MAX_VALUES} values; widen the step.` };
  const values: SweepValue[] = [];
  for (let at = start; at <= end; at += by) {
    if (whole && at % 10n ** BigInt(SCALE) !== 0n) return { ok: false, error: "An indicator setting takes whole numbers; use a whole step and range." };
    values.push(asValue(at, whole));
  }
  return { ok: true, values };
}

/** The number of combinations in the grid; zero when there is no parameter. */
export function combinationCount(counts: number[]): number {
  return counts.length === 0 ? 0 : counts.reduce((product, n) => product * n, 1);
}

/** Why the grid cannot be sent, or null. The API refuses the same cases. */
export function gridProblem(parameters: { path: string; count: number }[]): string | null {
  if (parameters.length === 0) return "Add a parameter to sweep.";
  const paths = parameters.map((p) => p.path);
  if (paths.some((p) => p === "")) return "Choose a value to sweep for every row.";
  if (new Set(paths).size !== paths.length) return "Each value can be swept once.";
  const total = combinationCount(parameters.map((p) => p.count));
  if (total > MAX_COMBINATIONS) return `${total} combinations is over the limit of ${MAX_COMBINATIONS}.`;
  return null;
}

/** "Hold out the last N %" becomes the split percent the API takes. */
export function splitPercentFromHoldout(holdout: string): { ok: true; percent: number } | { ok: false; error: string } {
  if (!/^\d{1,2}$/.test(holdout.trim())) return { ok: false, error: "Hold out a whole number between 10 and 90." };
  const n = Number(holdout);
  if (n < 10 || n > 90) return { ok: false, error: "Hold out a whole number between 10 and 90." };
  return { ok: true, percent: 100 - n };
}

/** A fraction as text ("0.0123") to a sign: -1, 0 or 1; null when it has no value. */
export function sign(value: string | null): -1 | 0 | 1 | null {
  if (value === null) return null;
  const units = toUnits(value);
  if (units === null) return null;
  return units < 0n ? -1 : units > 0n ? 1 : 0;
}

/** A row is highlighted only when it also made money on the part that was not used to rank it. */
export function holdsOutOfSample(row: SweepRow): boolean {
  return row.refused === null && sign(row.out_of_sample?.net_return ?? null) === 1;
}

/** Synthetic unless the data says otherwise; an empty source counts as synthetic. */
export function sweepIsSynthetic(source: string): boolean {
  return source === "" || source === "synthetic" || source === "fx_synthetic";
}

export function sweepRequestParameters(rows: { path: string; values: SweepValue[] }[]): SweepParameterInput[] {
  return rows.map((r) => ({ path: r.path, values: r.values }));
}

/** The chosen row's values written into a copy of the rule document, as an unsaved draft. */
export function applyRowValues(dsl: StrategyDsl, params: Record<string, SweepValue>): StrategyDsl {
  let next = dsl;
  for (const [path, value] of Object.entries(params)) {
    const steps: Path = path.split(".").flatMap((step) => {
      const match = /^([a-z_0-9]+)\[(\d+)\]$/.exec(step);
      return match ? [match[1] as string, Number(match[2])] : [step];
    });
    // Indicator ids sit in a list, so the id is found by position, not by key.
    if (steps[0] === "indicators" && Array.isArray((next as unknown as { indicators?: unknown }).indicators)) {
      const list = (next as unknown as { indicators: { id?: string }[] }).indicators;
      const at = list.findIndex((spec) => spec.id === steps[1]);
      if (at >= 0) next = setIn(next, ["indicators", at, "params", String(steps[3])], value);
      continue;
    }
    next = setIn(next, steps, value);
  }
  return next;
}

/** "Model premiums" or "Real premiums" for the badge; null for a run that trades no option. */
export function premiumBadge(source: PremiumSource | null | undefined): { text: string; real: boolean; tooltip: string; detail: string } | null {
  if (!source) return null;
  const real = source.source === "REAL";
  return {
    text: real ? "REAL PREMIUMS" : "MODEL PREMIUMS",
    real,
    tooltip: source.label,
    detail: real
      ? (source.note ?? source.label)
      : `${source.reason ?? source.label} Model premiums are not exchange prices.`,
  };
}
