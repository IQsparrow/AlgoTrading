import type { Mt5IndicatorName, Mt5IndicatorResponse } from "../api/mt5";
import type { Bar } from "./candles";
import { alignHistogram, alignSeries, type LinePoint, type OverlayLine, type PaneSpec } from "./indicators";

/**
 * Indicators for broker (MT5) symbols. The registry mirrors the server's (docs/29 section 10): each
 * entry names the indicator, whether it draws on the price pane or in its own pane, and its integer
 * parameters with the limits the server enforces. The existing fixed toggles of the Indian chart stay
 * as they are; broker charts can hold several instances of one indicator.
 */
export interface ParamDef {
  key: string;
  label: string;
  min: number;
  max: number;
  fallback: number;
}

export interface IndicatorDef {
  name: Mt5IndicatorName;
  label: string;
  kind: "overlay" | "pane";
  params: ParamDef[];
}

const period = (fallback: number): ParamDef => ({ key: "period", label: "Period", min: 1, max: 500, fallback });
const mult = (fallback: number): ParamDef => ({ key: "mult", label: "Multiplier", min: 1, max: 10, fallback });

export const INDICATOR_DEFS: IndicatorDef[] = [
  { name: "EMA", label: "EMA", kind: "overlay", params: [period(20)] },
  { name: "SMA", label: "SMA", kind: "overlay", params: [period(50)] },
  { name: "VWAP", label: "VWAP", kind: "overlay", params: [] },
  { name: "BBANDS", label: "Bollinger Bands", kind: "overlay", params: [period(20), mult(2)] },
  { name: "SUPERTREND", label: "SuperTrend", kind: "overlay", params: [period(10), mult(3)] },
  { name: "RSI", label: "RSI", kind: "pane", params: [period(14)] },
  {
    name: "MACD", label: "MACD", kind: "pane",
    params: [
      { key: "fast", label: "Fast", min: 1, max: 500, fallback: 12 },
      { key: "slow", label: "Slow", min: 1, max: 500, fallback: 26 },
      { key: "signal", label: "Signal", min: 1, max: 500, fallback: 9 },
    ],
  },
  { name: "ATR", label: "ATR", kind: "pane", params: [period(14)] },
  {
    name: "STOCH", label: "Stochastic", kind: "pane",
    params: [period(14), { key: "smooth", label: "Smooth", min: 1, max: 500, fallback: 3 }, { key: "signal", label: "Signal", min: 1, max: 500, fallback: 3 }],
  },
];

export const MAX_INDICATORS = 12;
const PALETTE = ["#e3b341", "#79c0ff", "#d2a8ff", "#ffa657", "#7ee787", "#58a6ff"];
const UP = "#26a69a";
const DOWN = "#ef5350";

export interface IndicatorSpec {
  id: string;
  name: Mt5IndicatorName;
  params: Record<string, number>;
  visible: boolean;
}

export function defOf(name: Mt5IndicatorName): IndicatorDef {
  return INDICATOR_DEFS.find((d) => d.name === name) ?? INDICATOR_DEFS[0];
}

export function isIndicatorName(value: unknown): value is Mt5IndicatorName {
  return INDICATOR_DEFS.some((d) => d.name === value);
}

export function defaultParams(name: Mt5IndicatorName): Record<string, number> {
  return Object.fromEntries(defOf(name).params.map((p) => [p.key, p.fallback]));
}

/** A new visible instance with default parameters and an id no other instance uses. */
export function newSpec(name: Mt5IndicatorName, existing: IndicatorSpec[]): IndicatorSpec {
  let n = 1;
  while (existing.some((s) => s.id === `${name}-${n}`)) n += 1;
  return { id: `${name}-${n}`, name, params: defaultParams(name), visible: true };
}

/** The reason these parameters are refused, or null. The server checks the same limits. */
export function checkParams(name: Mt5IndicatorName, params: Record<string, number>): string | null {
  for (const def of defOf(name).params) {
    const value = params[def.key];
    if (typeof value !== "number" || !Number.isInteger(value) || value < def.min || value > def.max) {
      return `${def.label} must be a whole number from ${def.min} to ${def.max}.`;
    }
  }
  if (name === "MACD" && params.fast >= params.slow) return "Fast must be below Slow.";
  return null;
}

export function specLabel(spec: Pick<IndicatorSpec, "name" | "params">): string {
  const def = defOf(spec.name);
  const values = def.params.map((p) => String(spec.params[p.key] ?? p.fallback));
  return values.length === 0 ? def.label : `${def.label} ${values.join("/")}`;
}

/** What the server is asked for: the parameter values only; the name and series are sent separately. */
export function specQuery(spec: Pick<IndicatorSpec, "params">): Record<string, number> {
  return { ...spec.params };
}

/** A same-key request signature, so a change of parameters or of the cursor refetches and nothing else does. */
export function specSignature(spec: IndicatorSpec): string {
  return `${spec.id}:${spec.name}:${JSON.stringify(spec.params)}`;
}

function onlyWhere(values: LinePoint[], keep: LinePoint[]): LinePoint[] {
  return values.map((point, i) => ("value" in point && "value" in keep[i] ? point : { time: point.time }));
}

/**
 * Layers for every visible instance whose answer has arrived: price-pane lines, and one pane per
 * oscillator. Every point is mapped onto `bars`, so a series never reaches past the last bar.
 */
export function buildIndicatorLayers(
  specs: IndicatorSpec[],
  responses: Record<string, Mt5IndicatorResponse>,
  bars: Bar[],
): { overlays: OverlayLine[]; panes: PaneSpec[] } {
  const overlays: OverlayLine[] = [];
  const panes: PaneSpec[] = [];
  let overlayIndex = 0;
  let paneIndex = 0;
  for (const spec of specs) {
    const response = responses[spec.id];
    if (!spec.visible || !response) continue;
    const label = specLabel(spec);
    const s = response.series;
    const def = defOf(spec.name);
    if (def.kind === "overlay") {
      const color = PALETTE[overlayIndex++ % PALETTE.length];
      if (spec.name === "BBANDS") {
        for (const key of ["upper", "middle", "lower"]) {
          overlays.push({ key: `${spec.id}:${key}`, title: `${label} ${key}`, color, data: alignSeries(s[key] ?? [], bars) });
        }
      } else if (spec.name === "SUPERTREND") {
        const line = alignSeries(s.value ?? [], bars);
        const direction = alignSeries(s.direction ?? [], bars);
        const up = direction.map((p): LinePoint => ("value" in p && p.value > 0 ? p : { time: p.time }));
        const down = direction.map((p): LinePoint => ("value" in p && p.value < 0 ? p : { time: p.time }));
        overlays.push({ key: `${spec.id}:up`, title: `${label} up`, color: UP, data: onlyWhere(line, up) });
        overlays.push({ key: `${spec.id}:down`, title: `${label} down`, color: DOWN, data: onlyWhere(line, down) });
      } else {
        overlays.push({ key: spec.id, title: label, color, data: alignSeries(s.value ?? [], bars) });
      }
      continue;
    }
    const color = PALETTE[paneIndex++ % PALETTE.length];
    if (spec.name === "MACD") {
      panes.push({
        id: spec.id, title: label, levels: [],
        lines: [
          { kind: "histogram", key: "histogram", title: "Histogram", data: alignHistogram(s.histogram ?? [], bars) },
          { kind: "line", key: "macd", title: "MACD", color: "#58a6ff", data: alignSeries(s.macd ?? [], bars) },
          { kind: "line", key: "signal", title: "Signal", color: "#ffa657", data: alignSeries(s.signal ?? [], bars) },
        ],
      });
    } else if (spec.name === "STOCH") {
      panes.push({
        id: spec.id, title: label, levels: [20, 80],
        lines: [
          { kind: "line", key: "k", title: "%K", color: "#58a6ff", data: alignSeries(s.k ?? [], bars) },
          { kind: "line", key: "d", title: "%D", color: "#ffa657", data: alignSeries(s.d ?? [], bars) },
        ],
      });
    } else {
      panes.push({
        id: spec.id, title: label, levels: spec.name === "RSI" ? [30, 70] : [],
        lines: [{ kind: "line", key: spec.id, title: label, color, data: alignSeries(s.value ?? [], bars) }],
      });
    }
  }
  return { overlays, panes };
}
