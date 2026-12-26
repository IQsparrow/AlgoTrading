import type { PremiumBreakout, RuleGroup, StrategyDsl } from "../api/types";
import { bumpVersion, cloneDsl, setIn } from "./strategyForm";

/** Rule document 1.8 (D157): buy the option whose premium rises first. Backtest only. */

export const BREAKOUT_VERSION = "1.8";
export const BREAKOUT_FEATURE = "an option premium breakout";
export const MAX_STRIKE_OFFSET = 5;

export const BREAKOUT_HELP =
  "Each day the strike is fixed at the reference time. The first side whose premium closes a bar this far above its premium at that time is bought at the next bar's open. One trade a day. Backtest only.";

/** Strikes out of the money for both sides; a negative number is in the money. */
export const STRIKE_CHOICES = Array.from({ length: MAX_STRIKE_OFFSET * 2 + 1 }, (_, i) => i - MAX_STRIKE_OFFSET).map((n) => ({
  value: String(n),
  label: n === 0 ? "At the money (ATM)" : `${Math.abs(n)} strike${Math.abs(n) === 1 ? "" : "s"} ${n > 0 ? "out of" : "in"} the money`,
}));

export const SIDE_CHOICES = [
  { value: "both", label: "Call or put, whichever rises first" },
  { value: "CE", label: "Call (CE) only" },
  { value: "PE", label: "Put (PE) only" },
];

export const RISE_CHOICES = [
  { value: "points", label: "Points of premium" },
  { value: "percent", label: "Percent of premium" },
];

/** A rule that never fires. The entry and exit rules are not read while the block is set. */
const never = (): RuleGroup => ({ type: "group", op: "AND", conditions: [{ type: "compare", left: "close", op: "<", right: { const: "0" } }] });
const blank = (op: ">" | "<", join: "AND" | "OR"): RuleGroup => ({ type: "group", op: join, conditions: [{ type: "compare", left: "close", op, right: { const: "" } }] });

export const DEFAULT_BREAKOUT: PremiumBreakout = {
  reference_time: "09:45",
  rise: { method: "points", value: "10" },
  strike_offset: 0,
  expiry: "NEXT_WEEK",
  sides: "both",
};

export function breakoutOf(dsl: StrategyDsl): PremiumBreakout | null {
  const block = dsl.premium_breakout;
  return block != null && typeof block === "object" ? block : null;
}

const MIN_PREMIUM_STOP = 5;

/**
 * On: the block replaces the entry and exit rules, the option selector, legs, short rules and
 * partial exits, and the stop becomes a percent of the premium. Off: the rules come back blank.
 */
export function setBreakout(dsl: StrategyDsl, on: boolean, start: PremiumBreakout = DEFAULT_BREAKOUT): StrategyDsl {
  const next = cloneDsl(dsl);
  if (!on) {
    delete next.premium_breakout;
    next.entry = blank(">", "AND");
    next.exit = blank("<", "OR");
    if (next.dsl_schema_version === BREAKOUT_VERSION) next.dsl_schema_version = "1.4";
    return next;
  }
  next.premium_breakout = { ...start, rise: { ...start.rise } };
  next.entry = never();
  next.exit = never();
  next.indicators = [];
  delete next.option;
  delete next.options;
  delete next.short_entry;
  delete next.short_exit;
  delete next.risk.partial_exits;
  const stop = next.risk.stop_loss;
  if (stop.method !== "percent" || !(Number(stop.value) >= MIN_PREMIUM_STOP)) next.risk.stop_loss = { method: "percent", value: "30" };
  const target = next.risk.target;
  if (target != null && target.method !== "percent" && target.method !== "rr") next.risk.target = { method: "rr", value: "2" };
  if (next.risk.trailing_stop?.enabled && next.risk.trailing_stop.method === "atr") next.risk.trailing_stop = { enabled: false };
  return bumpVersion(next, BREAKOUT_VERSION);
}

export function patchBreakout(dsl: StrategyDsl, patch: Partial<PremiumBreakout>): StrategyDsl {
  const now = breakoutOf(dsl);
  return now === null ? dsl : setIn(dsl, ["premium_breakout"], { ...now, ...patch });
}

/** "09:45, 10 points, ATM, next week" for a summary line. */
export function breakoutSummary(block: PremiumBreakout): string {
  const rise = block.rise.method === "points" ? `${block.rise.value} points` : `${block.rise.value} %`;
  const strike = STRIKE_CHOICES.find((c) => c.value === String(block.strike_offset))?.label ?? `offset ${block.strike_offset}`;
  const side = block.sides === "both" ? "call or put" : block.sides === "CE" ? "call" : "put";
  return `Buy the ${side} that rises ${rise} above its ${block.reference_time} premium · ${strike} · ${block.expiry.replace("_", " ").toLowerCase()}`;
}
