import type { CheckedBar, FlowMetric } from "../api/orderflowStrategy";
import type { OrderFlowCondition, RuleCondition, StrategyDsl } from "../api/types";
import { leaves } from "./ruleTree";
import { operandText } from "./strategyForm";
import { CONDITIONS, operandChoices } from "./strategyBuilder";

export const FLOW_VERSION = "1.7";

export function usesOrderFlow(dsl: StrategyDsl): boolean {
  return [dsl.entry, dsl.exit, dsl.short_entry, dsl.short_exit].some((group) => leaves(group).some((c) => c.type === "orderflow"));
}

/** A condition with the metric's own defaults, valid as it stands. */
export function newFlowCondition(metric: FlowMetric): OrderFlowCondition {
  const params = Object.fromEntries(metric.params.map((p) => [p.id, p.default]));
  const cond: OrderFlowCondition = { type: "orderflow", metric: metric.id, params };
  return metric.kind === "yes_no" ? cond : { ...cond, op: ">", value: metric.start };
}

/** What a value is counted in. XAU and PAXG are both one troy ounce of gold. */
export function unitText(metric: FlowMetric): string {
  return metric.unit === "base" ? "ounces" : metric.unit === "price" ? "USDT" : metric.unit;
}

/** "Stacked imbalance (Buyers, 10 ticks, 3)", "Delta is above 5 ounces". */
function describeFlow(cond: OrderFlowCondition, metrics: FlowMetric[]): string {
  const metric = metrics.find((m) => m.id === cond.metric);
  if (metric === undefined) return cond.metric.replace(/_/g, " ");
  const chosen = metric.params.flatMap((p) => {
    const value = cond.params[p.id];
    if (value === undefined || String(value) === "0") return []; // no limit
    const label = p.choices.find((c) => c.value === value)?.label ?? String(value);
    return [/^[\d.]+$/.test(label) ? `${p.label.toLowerCase()} ${label}` : label.toLowerCase()];
  });
  const name = chosen.length > 0 ? `${metric.label} (${chosen.join(", ")})` : metric.label;
  if (cond.op == null) return name;
  const unit = unitText(metric);
  return `${name} ${CONDITIONS.find((c) => c.value === cond.op)?.label ?? cond.op} ${cond.value ?? ""}${unit === "" ? "" : unit === "%" ? "%" : ` ${unit}`}`;
}

/** One rule in words, with the names the form uses. */
export function describeRule(cond: RuleCondition, dsl: StrategyDsl, metrics: FlowMetric[]): string {
  if (cond.type === "group") return cond.op === "AND" ? "All of these" : "Any of these";
  if (cond.type === "orderflow") return describeFlow(cond, metrics);
  const names = operandChoices(dsl);
  const side = (operand: typeof cond.left) => (typeof operand === "string" ? names.find((c) => c.value === operand)?.label : undefined) ?? operandText(operand);
  const how = cond.type === "crossover" ? `cross_${cond.direction}` : cond.op;
  return `${side(cond.left)} ${CONDITIONS.find((c) => c.value === how)?.label ?? how} ${side(cond.right)}`;
}

const SIDES = { long_entry: "Long entry", long_exit: "Long exit", short_entry: "Short entry", short_exit: "Short exit" } as const;
export type RuleSide = keyof typeof SIDES;
export const SIDE_NAMES: Record<RuleSide, string> = SIDES;

/** The bars at which a set of rules came to hold, newest first. The first bar has none before it, so it never counts. */
export function cameToHold(bars: CheckedBar[]): { bar: CheckedBar; sides: RuleSide[] }[] {
  return bars.slice(1).flatMap((bar, i) => {
    const sides = (Object.keys(SIDES) as RuleSide[]).filter((side) => bar[side] === true && bars[i][side] !== true);
    return sides.length > 0 ? [{ bar, sides }] : [];
  }).reverse();
}
