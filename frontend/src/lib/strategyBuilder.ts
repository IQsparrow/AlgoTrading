import type { CompareCondition, OrderFlowCondition, RuleCondition, RuleGroup, RuleOperand, StrategyDsl, StrategyIndicator } from "../api/types";
import { nodeAt } from "./ruleTree";
import { bumpVersion, cloneDsl, setIn, type Path, type Section } from "./strategyForm";

/**
 * Helpers behind the strategy form: indicators are added only when a rule needs one, rules are
 * picked from lists instead of typed ids, and short rules are one switch. The document they write
 * is the same rule document (docs/06); nothing here changes what the backend accepts.
 */

export interface IndicatorKind {
  type: string;
  label: string;
  help: string;
  /** Parameters and their defaults, in the order they are shown (the backend's defaults). */
  params: { key: string; label: string; value: number }[];
}

export const INDICATOR_KINDS: IndicatorKind[] = [
  { type: "EMA", label: "EMA", help: "Exponential moving average: trend, reacts fast.", params: [{ key: "period", label: "Period", value: 20 }] },
  { type: "SMA", label: "SMA", help: "Simple moving average: trend, smoother.", params: [{ key: "period", label: "Period", value: 50 }] },
  { type: "RSI", label: "RSI", help: "Momentum from 0 to 100; above 70 is strong, below 30 is weak.", params: [{ key: "period", label: "Period", value: 14 }] },
  { type: "ATR", label: "ATR", help: "Average range of a bar; used for ATR stops and targets.", params: [{ key: "period", label: "Period", value: 14 }] },
  { type: "MACD", label: "MACD", help: "Trend and momentum: MACD line, signal line, histogram.", params: [
    { key: "fast", label: "Fast", value: 12 }, { key: "slow", label: "Slow", value: 26 }, { key: "signal", label: "Signal", value: 9 }] },
  { type: "VWAP", label: "VWAP", help: "Volume-weighted average price of the day.", params: [] },
];

const MAX_INDICATORS = 12;

export function kindOf(type: string): IndicatorKind | undefined {
  return INDICATOR_KINDS.find((k) => k.type === type);
}

/** "EMA 20", "MACD 12/26/9", "VWAP". */
export function indicatorLabel(ind: StrategyIndicator): string {
  const kind = kindOf(ind.type);
  const values = (kind?.params ?? []).map((p) => ind.params[p.key]).filter((v) => v !== undefined);
  return values.length > 0 ? `${ind.type} ${values.join("/")}` : ind.type;
}

/** The id a new indicator gets from its type and parameters: ema_20, macd_12_26_9, vwap. */
function baseId(type: string, params: Record<string, number>): string {
  const kind = kindOf(type);
  const values = (kind?.params ?? []).map((p) => params[p.key]).filter((v) => v !== undefined);
  return [type.toLowerCase(), ...values].join("_").slice(0, 32);
}

function uniqueId(base: string, taken: string[]): string {
  if (!taken.includes(base)) return base;
  for (let n = 2; ; n += 1) {
    const id = `${base.slice(0, 29)}_${n}`;
    if (!taken.includes(id)) return id;
  }
}

export function canAddIndicator(dsl: StrategyDsl): boolean {
  return dsl.indicators.length < MAX_INDICATORS;
}

export function addIndicator(dsl: StrategyDsl, type: string): StrategyDsl {
  const kind = kindOf(type);
  if (!kind || !canAddIndicator(dsl)) return dsl;
  const params = Object.fromEntries(kind.params.map((p) => [p.key, p.value]));
  const id = uniqueId(baseId(type, params), dsl.indicators.map((i) => i.id));
  return setIn(dsl, ["indicators", dsl.indicators.length], { id, type, params });
}

const SECTIONS: Section[] = ["entry", "exit", "short_entry", "short_exit"];
const SECTION_NAMES: Record<Section, string> = { entry: "entry rule", exit: "exit rule", short_entry: "short entry rule", short_exit: "short exit rule" };

function refersTo(operand: RuleOperand, id: string): boolean {
  return typeof operand === "string" && (operand === id || operand.startsWith(`${id}.`));
}

function walk(conditions: RuleCondition[], visit: (c: Exclude<RuleCondition, RuleGroup>, index: number) => void): void {
  conditions.forEach((c, index) => {
    if (c.type === "group") walk(c.conditions, visit);
    else visit(c, index);
  });
}

/** Where an indicator is used, in words: "entry rule 1", "ATR stop". Empty when it can go. */
export function indicatorUses(dsl: StrategyDsl, index: number): string[] {
  const ind = dsl.indicators[index];
  if (!ind) return [];
  const uses: string[] = [];
  for (const section of SECTIONS) {
    const group = dsl[section];
    if (!group) continue;
    walk(group.conditions, (c, i) => {
      if (c.type === "orderflow") return;
      if (refersTo(c.left, ind.id) || refersTo(c.right, ind.id)) uses.push(`${SECTION_NAMES[section]} ${i + 1}`);
    });
  }
  if (ind.type === "ATR" && dsl.indicators.filter((i) => i.type === "ATR").length === 1) {
    const risk = dsl.risk;
    if (risk.stop_loss.method === "atr") uses.push("ATR stop");
    if (risk.target?.method === "atr") uses.push("ATR target");
    if (risk.trailing_stop?.enabled && risk.trailing_stop.method === "atr") uses.push("ATR trailing stop");
    if (risk.partial_exits?.steps.some((s) => s.method === "atr")) uses.push("ATR partial exit");
  }
  return [...new Set(uses)];
}

export function removeIndicator(dsl: StrategyDsl, index: number): StrategyDsl {
  if (indicatorUses(dsl, index).length > 0) return dsl;
  return setIn(dsl, ["indicators"], dsl.indicators.filter((_, i) => i !== index));
}

function renameOperand(operand: RuleOperand, from: string, to: string): RuleOperand {
  if (typeof operand !== "string") return operand;
  if (operand === from) return to;
  return operand.startsWith(`${from}.`) ? `${to}${operand.slice(from.length)}` : operand;
}

function renameIn(conditions: RuleCondition[], from: string, to: string): RuleCondition[] {
  return conditions.map((c) => {
    if (c.type === "group") return { ...c, conditions: renameIn(c.conditions, from, to) };
    return c.type === "orderflow" ? c : { ...c, left: renameOperand(c.left, from, to), right: renameOperand(c.right, from, to) };
  });
}

/**
 * Changes one parameter. An id that still reads as the old automatic name (ema_9) follows the new
 * value (ema_20), and every rule that used it is updated, so the JSON stays readable.
 */
export function setIndicatorParam(dsl: StrategyDsl, index: number, key: string, value: number): StrategyDsl {
  const ind = dsl.indicators[index];
  if (!ind) return dsl;
  const params = { ...ind.params, [key]: value };
  let id = ind.id;
  const oldBase = baseId(ind.type, ind.params);
  const automatic = ind.id === oldBase || new RegExp(`^${oldBase.slice(0, 29)}_\\d+$`).test(ind.id);
  if (automatic) {
    id = uniqueId(baseId(ind.type, params), dsl.indicators.filter((_, i) => i !== index).map((i) => i.id));
  }
  const next = cloneDsl(dsl);
  next.indicators[index] = { ...ind, id, params };
  if (id !== ind.id) {
    for (const section of SECTIONS) {
      const group = next[section];
      if (group) next[section] = { ...group, conditions: renameIn(group.conditions, ind.id, id) };
    }
  }
  return next;
}

export interface OperandChoice {
  value: string;
  label: string;
  group: "Price" | "Indicators";
}

const PRICES: OperandChoice[] = [
  { value: "close", label: "Close price", group: "Price" },
  { value: "open", label: "Open price", group: "Price" },
  { value: "high", label: "High price", group: "Price" },
  { value: "low", label: "Low price", group: "Price" },
  { value: "volume", label: "Volume", group: "Price" },
];

/** What a rule side can name: the bar's prices and the outputs of the indicators added. */
export function operandChoices(dsl: StrategyDsl): OperandChoice[] {
  const indicators = dsl.indicators.flatMap<OperandChoice>((ind) => {
    const label = indicatorLabel(ind);
    if (ind.type === "MACD") {
      return [
        { value: `${ind.id}.macd`, label: `${label} line`, group: "Indicators" },
        { value: `${ind.id}.signal`, label: `${label} signal`, group: "Indicators" },
        { value: `${ind.id}.histogram`, label: `${label} histogram`, group: "Indicators" },
      ];
    }
    return [{ value: ind.id, label, group: "Indicators" }];
  });
  return [...PRICES, ...indicators];
}

export const CONDITIONS = [
  { value: ">", label: "is above" },
  { value: ">=", label: "is at or above" },
  { value: "<", label: "is below" },
  { value: "<=", label: "is at or below" },
  { value: "==", label: "equals" },
  { value: "cross_above", label: "crosses above" },
  { value: "cross_below", label: "crosses below" },
];

export function conditionOf(c: Exclude<RuleCondition, RuleGroup | OrderFlowCondition>): string {
  return c.type === "crossover" ? `cross_${c.direction}` : c.op;
}

/** One list for compare and crossover: picking a cross turns the rule into a crossover and back. */
export function setCondition(dsl: StrategyDsl, path: Path, value: string): StrategyDsl {
  const current = nodeAt(dsl, path);
  if (current === null || current.type === "group" || current.type === "orderflow") return dsl;
  const replacement: RuleCondition = value.startsWith("cross_")
    ? { type: "crossover", left: current.left, right: current.right, direction: value === "cross_above" ? "above" : "below" }
    : { type: "compare", left: current.left, op: value as CompareCondition["op"], right: current.right };
  return setIn(dsl, path, replacement);
}

export function setOperand(dsl: StrategyDsl, path: Path, side: "left" | "right", operand: RuleOperand): StrategyDsl {
  const current = nodeAt(dsl, path);
  if (current === null || current.type === "group" || current.type === "orderflow") return dsl;
  return setIn(dsl, [...path, side], operand);
}

/** A new rule starts on the last indicator added (or the close) against a number to fill in. */
export function newRule(dsl: StrategyDsl): RuleCondition {
  const last = operandChoices(dsl).filter((c) => c.group === "Indicators").pop();
  return { type: "compare", left: last?.value ?? "close", op: ">", right: { const: "" } };
}

const MIRROR: Record<CompareCondition["op"], CompareCondition["op"]> = { ">": "<", ">=": "<=", "<": ">", "<=": ">=", "==": "==" };

/** Figures whose sign says which side: for a short, the same distance on the other side of zero. */
const SIGNED = ["delta", "delta_percent", "delta_streak", "cvd_session", "cvd_change", "dom_imbalance", "vwap_distance", "poc_distance", "vah_distance", "val_distance"];
const OPPOSITE: Record<string, string> = { BUY: "SELL", SELL: "BUY", BID: "ASK", ASK: "BID", UP: "DOWN", DOWN: "UP" };
const OTHER_LEVEL: Record<string, string> = { vah_distance: "val_distance", val_distance: "vah_distance" };

function negate(value: string): string {
  if (Number(value) === 0 || value === "") return value;
  return value.startsWith("-") ? value.slice(1) : `-${value.replace(/^\+/, "")}`;
}

function mirrorFlow(c: OrderFlowCondition): OrderFlowCondition {
  const params = Object.fromEntries(Object.entries(c.params).map(([key, value]) => [key, OPPOSITE[value] ?? value]));
  const next = { ...c, metric: OTHER_LEVEL[c.metric] ?? c.metric, params };
  if (!SIGNED.includes(c.metric) || c.op == null) return next;
  return { ...next, op: MIRROR[c.op], value: negate(c.value ?? "") };
}

function mirror(conditions: RuleCondition[]): RuleCondition[] {
  return conditions.map((c) => {
    if (c.type === "group") return { ...c, conditions: mirror(c.conditions) };
    if (c.type === "orderflow") return mirrorFlow(c);
    if (c.type === "crossover") return { ...c, direction: c.direction === "above" ? "below" : "above" };
    return { ...c, op: MIRROR[c.op] };
  });
}

export function hasShortRules(dsl: StrategyDsl): boolean {
  return dsl.short_entry != null || dsl.short_exit != null;
}

/** On: short rules start as the mirror of the long rules (above becomes below). Off: both go. */
export function setShortRules(dsl: StrategyDsl, on: boolean): StrategyDsl {
  if (!on) {
    return setIn(setIn(dsl, ["short_entry"], undefined), ["short_exit"], undefined);
  }
  if (hasShortRules(dsl)) return dsl;
  const next = bumpVersion(dsl, "1.1");
  next.short_entry = { ...dsl.entry, conditions: mirror(dsl.entry.conditions) };
  next.short_exit = { ...dsl.exit, conditions: mirror(dsl.exit.conditions) };
  return next;
}

/** A new strategy: no indicators, one rule each to fill in, and a 1 % stop. `allDay`: for markets that do not keep Indian hours. */
export function blankDsl(name = "New strategy", allDay = false): StrategyDsl {
  const rule = (op: ">" | "<"): RuleCondition => ({ type: "compare", left: "close", op, right: { const: "" } });
  return {
    dsl_schema_version: "1.0",
    meta: { name },
    context: { timeframe: "15m", session_filter: allDay ? null : { start: "09:15", end: "15:15" } },
    indicators: [],
    entry: { type: "group", op: "AND", conditions: [rule(">")] },
    exit: { type: "group", op: "OR", conditions: [rule("<")] },
    risk: { position_sizing: { method: "fixed_qty", value: "1" }, stop_loss: { method: "percent", value: "1" }, target: { method: "rr", value: "2" } },
  };
}
