import { ApiError, errorMessage } from "../api/client";
import type { OptionLeg, PartialExitStep, PartialExits, StrategyDsl } from "../api/types";
import { bumpVersion, cloneDsl, setIn } from "./strategyForm";

/** Rule document 1.5 (D111): partial exits and multi-leg options. Both are backtest only. */

export const MAX_LEGS = 4;
export const MAX_STEPS = 3;
export const NO_PAPER_NOTE = "Backtest only: a strategy with partial exits or option legs cannot be deployed to paper.";

const DEC = /^\d{1,12}(\.\d{1,8})?$/;
const SCALE = 8;

export type LegPresetId = "vertical" | "straddle" | "strangle" | "iron_condor";

const leg = (action: OptionLeg["action"], right: OptionLeg["right"], moneyness: string): OptionLeg => ({ action, right, moneyness, expiry: "CURRENT_WEEK", ratio: 1 });

export const LEG_PRESETS: { id: LegPresetId; label: string; legs: OptionLeg[] }[] = [
  { id: "vertical", label: "Vertical spread", legs: [leg("BUY", "CE", "ATM"), leg("SELL", "CE", "ATM+2")] },
  { id: "straddle", label: "Straddle", legs: [leg("BUY", "CE", "ATM"), leg("BUY", "PE", "ATM")] },
  { id: "strangle", label: "Strangle", legs: [leg("BUY", "CE", "ATM+2"), leg("BUY", "PE", "ATM-2")] },
  { id: "iron_condor", label: "Iron condor", legs: [leg("SELL", "CE", "ATM+1"), leg("BUY", "CE", "ATM+3"), leg("SELL", "PE", "ATM-1"), leg("BUY", "PE", "ATM-3")] },
];

export const legsOf = (dsl: StrategyDsl): OptionLeg[] | null => (Array.isArray(dsl.options) ? dsl.options : null);

export const hasPartialExits = (dsl: StrategyDsl): boolean => dsl.risk.partial_exits != null;

/** True when the document uses either 1.5 block. */
export const usesVersion15 = (dsl: StrategyDsl): boolean => legsOf(dsl) !== null || hasPartialExits(dsl);

/** Which backtest-only features a document uses, in the words the API uses. */
export function backtestOnlyFeatures(dsl: unknown): string[] {
  const doc = dsl as { options?: unknown; premium_breakout?: unknown; risk?: { partial_exits?: unknown } } | null;
  const out: string[] = [];
  if (doc?.risk?.partial_exits != null) out.push("partial exits");
  if (Array.isArray(doc?.options)) out.push("multi-leg options");
  if (doc?.premium_breakout != null) out.push("an option premium breakout");
  return out;
}

/** Version 1.5 only while a block needs it; otherwise it falls back to 1.4, which every older feature fits. */
function settleVersion(dsl: StrategyDsl): StrategyDsl {
  if (usesVersion15(dsl)) return bumpVersion(dsl, "1.5");
  return dsl.dsl_schema_version === "1.5" ? { ...cloneDsl(dsl), dsl_schema_version: "1.4" } : dsl;
}

/** Legs replace the single selector. Stop and target switch to percent when they used a method legs refuse; trailing and partial exits go off. */
export function setLegs(dsl: StrategyDsl, legs: OptionLeg[] | null): StrategyDsl {
  if (legs === null) return settleVersion(setIn(dsl, ["options"], undefined));
  let next = setIn(setIn(dsl, ["option"], undefined), ["options"], legs.map((l) => ({ ...l })));
  const allowed = (method: string | undefined) => method === "percent" || method === "points";
  if (!allowed(next.risk.stop_loss.method)) next = setIn(next, ["risk", "stop_loss", "method"], "percent");
  if (next.risk.target != null && !allowed(next.risk.target.method)) next = setIn(next, ["risk", "target", "method"], "percent");
  if (next.risk.trailing_stop?.enabled) next = setIn(next, ["risk", "trailing_stop"], { enabled: false });
  if (next.risk.partial_exits != null) next = setIn(next, ["risk", "partial_exits"], undefined);
  return settleVersion(next);
}

export const applyPreset = (dsl: StrategyDsl, id: LegPresetId): StrategyDsl =>
  setLegs(dsl, LEG_PRESETS.find((p) => p.id === id)?.legs ?? null);

export function setLeg(dsl: StrategyDsl, index: number, patch: Partial<OptionLeg>): StrategyDsl {
  const legs = legsOf(dsl);
  return legs === null ? dsl : setIn(dsl, ["options"], legs.map((l, i) => (i === index ? { ...l, ...patch } : l)));
}

export function addLeg(dsl: StrategyDsl): StrategyDsl {
  const legs = legsOf(dsl) ?? [];
  if (legs.length >= MAX_LEGS) return dsl;
  const expiry = legs[0]?.expiry ?? "CURRENT_WEEK";
  return setIn(dsl, ["options"], [...legs, { ...leg("BUY", "CE", "ATM"), expiry }]);
}

export function removeLeg(dsl: StrategyDsl, index: number): StrategyDsl {
  const legs = legsOf(dsl);
  return legs === null ? dsl : setIn(dsl, ["options"], legs.filter((_, i) => i !== index));
}

export function atrIndicatorPresent(dsl: StrategyDsl): boolean {
  return dsl.indicators.some((i) => i.type === "ATR");
}

/** Partial-exit methods allowed now: the single option selector takes percent and rr; ATR needs an ATR indicator. */
export function partialMethods(dsl: StrategyDsl): { value: string; label?: string; disabled?: boolean }[] {
  const single = dsl.option != null;
  return [
    { value: "rr", label: "rr (risk multiple)" },
    { value: "percent" },
    { value: "points", disabled: single },
    { value: "atr", disabled: single || !atrIndicatorPresent(dsl) },
  ];
}

export function partialOf(dsl: StrategyDsl): PartialExits | null {
  return dsl.risk.partial_exits ?? null;
}

const NEW_STEP: PartialExitStep = { method: "rr", value: "1", close_percent: "50" };

/** Turning it on starts with one step at 1R closing half. Turning it off removes the key. */
export function setPartialEnabled(dsl: StrategyDsl, on: boolean): StrategyDsl {
  if (!on) return settleVersion(setIn(dsl, ["risk", "partial_exits"], undefined));
  const method = dsl.option != null ? "percent" : "rr";
  return settleVersion(setIn(dsl, ["risk", "partial_exits"], { steps: [{ ...NEW_STEP, method }], move_stop_to_entry: false }));
}

function withSteps(dsl: StrategyDsl, steps: PartialExitStep[]): StrategyDsl {
  const current = partialOf(dsl);
  return setIn(dsl, ["risk", "partial_exits"], { steps, move_stop_to_entry: current?.move_stop_to_entry ?? false });
}

export function setPartialStep(dsl: StrategyDsl, index: number, patch: Partial<PartialExitStep>): StrategyDsl {
  const current = partialOf(dsl);
  return current === null ? dsl : withSteps(dsl, current.steps.map((s, i) => (i === index ? { ...s, ...patch } : s)));
}

export function addPartialStep(dsl: StrategyDsl): StrategyDsl {
  const current = partialOf(dsl);
  if (current === null || current.steps.length >= MAX_STEPS) return dsl;
  const last = current.steps[current.steps.length - 1];
  const lastUnits = last ? units(last.value) : null;
  const value = lastUnits === null ? "2" : fromUnits(lastUnits + 10n ** BigInt(SCALE));
  return withSteps(dsl, [...current.steps, { method: last?.method ?? "rr", value, close_percent: "25" }]);
}

export function removePartialStep(dsl: StrategyDsl, index: number): StrategyDsl {
  const current = partialOf(dsl);
  if (current === null) return dsl;
  const steps = current.steps.filter((_, i) => i !== index);
  return steps.length === 0 ? setPartialEnabled(dsl, false) : withSteps(dsl, steps);
}

export function setMoveStopToEntry(dsl: StrategyDsl, on: boolean): StrategyDsl {
  const current = partialOf(dsl);
  return current === null ? dsl : setIn(dsl, ["risk", "partial_exits"], { ...current, move_stop_to_entry: on });
}

function units(text: string): bigint | null {
  if (!DEC.test(text.trim())) return null;
  const [whole = "0", fraction = ""] = text.trim().split(".");
  return BigInt(whole + fraction.padEnd(SCALE, "0"));
}

function fromUnits(value: bigint): string {
  const digits = value.toString().padStart(SCALE + 1, "0");
  const fraction = digits.slice(-SCALE).replace(/0+$/, "");
  return `${digits.slice(0, -SCALE)}${fraction ? `.${fraction}` : ""}`;
}

/** The share of the original quantity left for the target or stop, as text, or null while a share is not a plain number. */
export function remainderPercent(steps: PartialExitStep[]): string | null {
  let sum = 0n;
  for (const step of steps) {
    const u = units(step.close_percent);
    if (u === null) return null;
    sum += u;
  }
  const rest = 100n * 10n ** BigInt(SCALE) - sum;
  return rest <= 0n ? "0" : fromUnits(rest);
}

/** "25 % stays for the target / stop", or the reason the shares do not leave a remainder. */
export function remainderText(steps: PartialExitStep[]): string {
  const rest = remainderPercent(steps);
  if (rest === null) return "Enter each share as a plain number.";
  if (rest === "0") return "The shares must add up to less than 100 %.";
  return `${rest} % stays for the target / stop`;
}

/** The API's BACKTEST_ONLY_FEATURE refusal in plain words, or null for any other error. */
export function backtestOnlyText(err: unknown): string | null {
  if (!(err instanceof ApiError) || err.code !== "BACKTEST_ONLY_FEATURE") return null;
  const features = (err.details as { features?: unknown } | null | undefined)?.features;
  const list = Array.isArray(features) && features.length > 0 ? ` Used here: ${features.join(", ")}.` : "";
  return `Backtest only: ${err.message}.${list} Run it from Backtests instead.`;
}

/** The refusal text when it is one, else the usual error message. */
export const refusalMessage = (err: unknown): string => backtestOnlyText(err) ?? errorMessage(err);
