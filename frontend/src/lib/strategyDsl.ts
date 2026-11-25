import type { RuleCondition, RuleOperand, StrategyDsl, Timeframe } from "../api/types";

/** Fields the Strategy Studio form edits on top of the EMA + RSI template. */
export interface EmaRsiParams {
  fastPeriod: number;
  slowPeriod: number;
  rsiThreshold: string;
  timeframe: Timeframe;
  sessionStart: string;
  sessionEnd: string;
  stopPercent: string;
  targetRr: string;
  sizingPercent: string;
}

export const EMA_RSI_DEFAULTS: EmaRsiParams = {
  fastPeriod: 9,
  slowPeriod: 21,
  rsiThreshold: "50",
  timeframe: "15m",
  sessionStart: "09:15",
  sessionEnd: "15:15",
  stopPercent: "1.5",
  targetRr: "2",
  sizingPercent: "10",
};

export type ParsedDsl = { ok: true; dsl: StrategyDsl } | { ok: false; error: string };

export function parseDsl(text: string): ParsedDsl {
  try {
    return { ok: true, dsl: JSON.parse(text) as StrategyDsl };
  } catch {
    return { ok: false, error: "DSL is not valid JSON" };
  }
}

/**
 * Applies form fields to a DSL that follows the EMA + RSI template ids
 * (`ema_fast`, `ema_slow`, `rsi14`). Returns a new object; `base` is not mutated.
 */
export function applyEmaRsiParams(base: StrategyDsl, p: EmaRsiParams): StrategyDsl {
  const dsl = JSON.parse(JSON.stringify(base)) as StrategyDsl;
  for (const ind of dsl.indicators) {
    if (ind.id === "ema_fast") {
      ind.params.period = p.fastPeriod;
    } else if (ind.id === "ema_slow") {
      ind.params.period = p.slowPeriod;
    }
  }
  dsl.entry.conditions = dsl.entry.conditions.map((c) =>
    c.type === "compare" && c.left === "rsi14" ? { ...c, right: { const: p.rsiThreshold } } : c,
  );
  dsl.context.timeframe = p.timeframe;
  dsl.context.session_filter = { start: p.sessionStart, end: p.sessionEnd };
  dsl.risk.stop_loss.value = p.stopPercent;
  dsl.risk.position_sizing.value = p.sizingPercent;
  dsl.risk.target = { method: "rr", value: p.targetRr };
  return dsl;
}

export function operandLabel(op: RuleOperand): string {
  return typeof op === "string" ? op : op.const;
}

export function conditionLabel(c: RuleCondition): string {
  if (c.type === "compare") {
    return `${operandLabel(c.left)} ${c.op} ${operandLabel(c.right)}`;
  }
  if (c.type === "crossover") {
    return `${operandLabel(c.left)} crosses ${c.direction} ${operandLabel(c.right)}`;
  }
  return `${c.op} group (${c.conditions.length})`;
}

export interface GraphNode {
  id: string;
  label: string;
  kind: "source" | "indicator" | "rule" | "order" | "risk";
  x: number;
  y: number;
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
}

export interface StrategyGraph {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

const ROW = 84;
const SOURCE_X = 0;
const RULE_X = 320;
const ORDER_X = 640;
const PRICE_SOURCES = ["open", "high", "low", "close", "volume"];

/**
 * Derives a read-only dataflow graph from a DSL: indicators and prices feed entry/exit rules,
 * rules feed the ENTER_LONG / EXIT orders, and the risk settings sit alongside.
 * Layout is left-to-right by column; the graph is for inspection, not editing.
 */
export function dslToGraph(dsl: StrategyDsl): StrategyGraph {
  const nodes: GraphNode[] = [];
  const edges: GraphEdge[] = [];
  const indicatorIds = new Set<string>();

  dsl.indicators.forEach((ind, i) => {
    indicatorIds.add(ind.id);
    const params = Object.entries(ind.params)
      .map(([k, v]) => `${k} ${v}`)
      .join(", ");
    nodes.push({
      id: `ind:${ind.id}`,
      label: `${ind.type} ${ind.id}${params ? ` (${params})` : ""}`,
      kind: "indicator",
      x: SOURCE_X,
      y: i * ROW,
    });
  });

  const priceIds = new Set<string>();
  const sourceFor = (ref: string): string | null => {
    if (PRICE_SOURCES.includes(ref)) {
      const id = `price:${ref}`;
      if (!priceIds.has(id)) {
        priceIds.add(id);
        nodes.push({
          id,
          label: ref,
          kind: "source",
          x: SOURCE_X,
          y: (dsl.indicators.length + priceIds.size - 1) * ROW,
        });
      }
      return id;
    }
    const indicatorId = ref.split(".")[0];
    return indicatorIds.has(indicatorId) ? `ind:${indicatorId}` : null;
  };

  let ruleRow = 0;
  const visit = (cond: RuleCondition, target: string, path: string): void => {
    const id = `rule:${path}`;
    nodes.push({ id, label: conditionLabel(cond), kind: "rule", x: RULE_X, y: ruleRow * ROW });
    ruleRow += 1;
    edges.push({ id: `e${edges.length}`, source: id, target });

    if (cond.type === "group") {
      cond.conditions.forEach((child, i) => visit(child, id, `${path}.${i}`));
      return;
    }
    for (const operand of [cond.left, cond.right]) {
      if (typeof operand !== "string") {
        continue;
      }
      const src = sourceFor(operand);
      if (src) {
        edges.push({ id: `e${edges.length}`, source: src, target: id });
      }
    }
  };

  const orderY = (row: number) => row * ROW;

  nodes.push({
    id: "order:entry",
    label: `ENTER_LONG (${dsl.entry.op})`,
    kind: "order",
    x: ORDER_X,
    y: orderY(0),
  });
  dsl.entry.conditions.forEach((c, i) => visit(c, "order:entry", `entry.${i}`));

  const exitStart = Math.max(ruleRow, 1);
  nodes.push({
    id: "order:exit",
    label: `EXIT (${dsl.exit.op})`,
    kind: "order",
    x: ORDER_X,
    y: orderY(exitStart),
  });
  dsl.exit.conditions.forEach((c, i) => visit(c, "order:exit", `exit.${i}`));

  if (dsl.short_entry && dsl.short_exit) {
    const shortStart = ruleRow + 1;
    nodes.push({
      id: "order:short",
      label: `ENTER_SHORT (${dsl.short_entry.op})`,
      kind: "order",
      x: ORDER_X,
      y: orderY(shortStart),
    });
    dsl.short_entry.conditions.forEach((c, i) => visit(c, "order:short", `short.${i}`));
    nodes.push({
      id: "order:cover",
      label: `EXIT_SHORT (${dsl.short_exit.op})`,
      kind: "order",
      x: ORDER_X,
      y: orderY(ruleRow + 1),
    });
    dsl.short_exit.conditions.forEach((c, i) => visit(c, "order:cover", `cover.${i}`));
  }

  const risk = dsl.risk;
  const target = risk.target ? `, target ${risk.target.method} ${risk.target.value}` : "";
  nodes.push({
    id: "risk",
    label: `Stop ${risk.stop_loss.method} ${risk.stop_loss.value}${target}; size ${risk.position_sizing.method} ${risk.position_sizing.value}`,
    kind: "risk",
    x: ORDER_X,
    y: orderY(ruleRow + 1),
  });

  return { nodes, edges };
}
