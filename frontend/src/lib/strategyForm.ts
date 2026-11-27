import type { RuleCondition, RuleOperand, StrategyDsl, ValidationIssue } from "../api/types";

export type Path = (string | number)[];
export type Section = "entry" | "exit" | "short_entry" | "short_exit";

const VERSIONS = ["1.0", "1.1", "1.2", "1.3", "1.4"];

export const MARKET_SESSIONS = [
  { value: "sydney", label: "Sydney" },
  { value: "tokyo", label: "Tokyo" },
  { value: "london", label: "London" },
  { value: "new_york", label: "New York" },
];

export function cloneDsl(dsl: StrategyDsl): StrategyDsl {
  return JSON.parse(JSON.stringify(dsl)) as StrategyDsl;
}

/** Raises dsl_schema_version to at least `min`; a newer version is kept. */
export function bumpVersion(dsl: StrategyDsl, min: string): StrategyDsl {
  const next = cloneDsl(dsl);
  if (VERSIONS.indexOf(next.dsl_schema_version) < VERSIONS.indexOf(min)) {
    next.dsl_schema_version = min;
  }
  return next;
}

export function getIn(root: unknown, path: Path): unknown {
  let node: unknown = root;
  for (const key of path) {
    if (node === null || typeof node !== "object") {
      return undefined;
    }
    node = (node as Record<string | number, unknown>)[key];
  }
  return node;
}

/** Sets a value at a path on a copy. `undefined` deletes the key. */
export function setIn(dsl: StrategyDsl, path: Path, value: unknown): StrategyDsl {
  const next = cloneDsl(dsl);
  let node = next as unknown as Record<string | number, unknown>;
  path.slice(0, -1).forEach((key, i) => {
    const following = path[i + 1];
    if (node[key] === null || typeof node[key] !== "object") {
      node[key] = typeof following === "number" ? [] : {};
    }
    node = node[key] as Record<string | number, unknown>;
  });
  const last = path[path.length - 1];
  if (value === undefined) {
    delete node[last];
  } else {
    node[last] = value;
  }
  return next;
}

/** exit_time needs DSL 1.3; clearing it removes the key and leaves the version alone. */
export function setExitTime(dsl: StrategyDsl, value: string): StrategyDsl {
  const text = value.trim();
  if (text === "") {
    return setIn(dsl, ["context", "exit_time"], undefined);
  }
  return bumpVersion(setIn(dsl, ["context", "exit_time"], text), "1.3");
}

/** The chosen Forex centres, in the fixed order of MARKET_SESSIONS; unknown values from the JSON are kept at the end. */
export function marketSessionsOf(dsl: StrategyDsl): string[] {
  const list = dsl.context.market_sessions;
  return Array.isArray(list) ? list.filter((s): s is string => typeof s === "string") : [];
}

/** market_sessions needs DSL 1.4; an empty choice removes the key and leaves the version alone. */
export function setMarketSessions(dsl: StrategyDsl, sessions: string[]): StrategyDsl {
  if (sessions.length === 0) {
    return setIn(dsl, ["context", "market_sessions"], undefined);
  }
  const known = MARKET_SESSIONS.map((s) => s.value).filter((v) => sessions.includes(v));
  const extra = sessions.filter((v) => !known.includes(v));
  return bumpVersion(setIn(dsl, ["context", "market_sessions"], [...known, ...extra]), "1.4");
}

export interface TrailingPatch {
  enabled?: boolean;
  method?: "percent" | "atr";
  value?: string;
}

export function trailingOf(dsl: StrategyDsl): { enabled: boolean; method: string; value: string } {
  const t = dsl.risk.trailing_stop;
  return { enabled: t?.enabled ?? false, method: t?.method ?? "percent", value: t?.value ?? "" };
}

/** Off writes a bare `{enabled:false}`; on fills a percent method and value when missing. */
export function setTrailing(dsl: StrategyDsl, patch: TrailingPatch): StrategyDsl {
  const current = dsl.risk.trailing_stop ?? { enabled: false };
  if (patch.enabled === false) {
    return setIn(dsl, ["risk", "trailing_stop"], { enabled: false });
  }
  const merged: Record<string, unknown> = { ...current, ...patch };
  if (merged.enabled === true) {
    merged.method = merged.method ?? "percent";
    merged.value = merged.value ?? "1";
  }
  return setIn(dsl, ["risk", "trailing_stop"], merged);
}

/** ATR trailing needs an ATR indicator and is refused for option strategies. */
export function atrTrailingAvailable(dsl: StrategyDsl): boolean {
  return dsl.indicators.some((i) => i.type === "ATR") && dsl.option === undefined;
}

export function operandText(operand: RuleOperand): string {
  return typeof operand === "string" ? operand : operand.const;
}

const NUMBER = /^-?\d+(\.\d+)?$/;

/** A number is a constant; anything else names a price or indicator. */
export function operandFromText(text: string): RuleOperand {
  const trimmed = text.trim();
  return NUMBER.test(trimmed) ? { const: trimmed } : trimmed;
}

export interface RuleRow {
  index: number;
  type: "compare" | "crossover";
  left: string;
  /** The comparison, or "above" / "below" for a crossover. */
  op: string;
  right: string;
}

export interface RulesView {
  op: "AND" | "OR";
  rows: RuleRow[];
  /** Nested groups are shown as a count; edit them in JSON. */
  groups: number;
}

export function rulesView(dsl: StrategyDsl, section: Section): RulesView | null {
  const group = dsl[section];
  if (group === undefined) {
    return null;
  }
  const rows: RuleRow[] = [];
  let groups = 0;
  group.conditions.forEach((c, index) => {
    if (c.type === "compare") {
      rows.push({ index, type: "compare", left: operandText(c.left), op: c.op, right: operandText(c.right) });
    } else if (c.type === "crossover") {
      rows.push({ index, type: "crossover", left: operandText(c.left), op: c.direction, right: operandText(c.right) });
    } else {
      groups += 1;
    }
  });
  return { op: group.op, rows, groups };
}

export function setRule(
  dsl: StrategyDsl,
  section: Section,
  index: number,
  patch: Partial<Pick<RuleRow, "left" | "op" | "right">>,
): StrategyDsl {
  const current = dsl[section]?.conditions[index];
  if (current === undefined || current.type === "group") {
    return dsl;
  }
  const next: Record<string, unknown> = { ...current };
  if (patch.left !== undefined) {
    next.left = operandFromText(patch.left);
  }
  if (patch.right !== undefined) {
    next.right = operandFromText(patch.right);
  }
  if (patch.op !== undefined) {
    next[current.type === "compare" ? "op" : "direction"] = patch.op;
  }
  return setIn(dsl, [section, "conditions", index], next);
}

export function setRuleKind(dsl: StrategyDsl, section: Section, index: number, kind: RuleRow["type"]): StrategyDsl {
  const current = dsl[section]?.conditions[index];
  if (current === undefined || current.type === "group" || current.type === kind) {
    return dsl;
  }
  const replacement: RuleCondition =
    kind === "crossover"
      ? { type: "crossover", left: current.left, right: current.right, direction: "above" }
      : { type: "compare", left: current.left, op: ">", right: current.right };
  return setIn(dsl, [section, "conditions", index], replacement);
}

export function addRule(dsl: StrategyDsl, section: Section): StrategyDsl {
  const group = dsl[section];
  if (group === undefined) {
    return dsl;
  }
  const left = dsl.indicators[0]?.id ?? "close";
  return setIn(dsl, [section, "conditions", group.conditions.length], {
    type: "compare",
    left,
    op: ">",
    right: { const: "0" },
  });
}

export function removeRule(dsl: StrategyDsl, section: Section, index: number): StrategyDsl {
  const group = dsl[section];
  if (group === undefined || group.conditions.length <= 1) {
    return dsl;
  }
  return setIn(
    dsl,
    [section, "conditions"],
    group.conditions.filter((_, i) => i !== index),
  );
}

/** One readable sentence for a rule row, for example "ema_fast crosses above ema_slow". */
export function ruleSentence(row: RuleRow): string {
  return row.type === "crossover" ? `${row.left} crosses ${row.op} ${row.right}` : `${row.left} ${row.op} ${row.right}`;
}

export function setPeriod(dsl: StrategyDsl, index: number, period: number): StrategyDsl {
  return setIn(dsl, ["indicators", index, "params", "period"], period);
}

export function addOptionSelector(dsl: StrategyDsl, right: "CE" | "PE" = "CE"): StrategyDsl {
  return bumpVersion(
    setIn(dsl, ["option"], { right, moneyness: "ATM", expiry: "CURRENT_WEEK" }),
    "1.2",
  );
}

export function removeOptionSelector(dsl: StrategyDsl): StrategyDsl {
  return setIn(dsl, ["option"], undefined);
}

/** `entry.conditions[0].left` from path parts. */
export function pathOf(...parts: (string | number)[]): string {
  return parts.reduce<string>((out, part) => {
    if (typeof part === "number") {
      return `${out}[${part}]`;
    }
    return out === "" ? part : `${out}.${part}`;
  }, "");
}

function covers(prefix: string, path: string): boolean {
  return path === prefix || path.startsWith(`${prefix}.`) || path.startsWith(`${prefix}[`);
}

/**
 * Messages for a field. An issue at the field or below it counts; so does an issue on the parent
 * object whose text names this field (for example `risk.trailing_stop` "needs method and value").
 */
export function issuesFor(issues: ValidationIssue[], path: string): string[] {
  const last = path.split(/[.[\]]/).filter(Boolean).pop() ?? path;
  return issues
    .filter((i) => covers(path, i.path) || (covers(i.path, path) && i.path !== path && i.message.includes(last)))
    .map((i) => i.message.replace(/^Value error, /, ""));
}

/** A stable DOM id for a field path, so an issue in the list can focus its field. */
export function fieldId(path: string): string {
  return `f-${path.replace(/[^a-zA-Z0-9]+/g, "-").replace(/-$/, "")}`;
}

/** The id of the field an issue belongs to: the exact field, or the first field under its path. */
export function focusTarget(ids: string[], issuePath: string): string | null {
  const exact = fieldId(issuePath);
  if (ids.includes(exact)) {
    return exact;
  }
  return ids.find((id) => id.startsWith(`${exact}-`)) ?? null;
}
