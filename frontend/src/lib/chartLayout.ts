import type { ChartTimeframe, Instrument } from "../api/types";
import { isChartTimeframe } from "./chartTimeframes";
import { DEFAULT_STYLE, readChartStyle, type ChartStyle } from "./chartStyle";
import { isInstrument } from "./watchlistStore";

/** The Chart screen's layout: how many panes, which one is active, and each pane's own instrument and timeframe. */
export const CHART_LAYOUT_VERSION = 1;
export const CHART_LAYOUT_KEY = `algo.chartLayout.v${CHART_LAYOUT_VERSION}`;

export const LAYOUTS = [1, 2, 4] as const;
export type LayoutCount = (typeof LAYOUTS)[number];

/** Settings are kept for every slot, so going from 4 charts to 1 and back brings the other three back as they were. */
export const DEFAULT_TIMEFRAMES: ChartTimeframe[] = ["1d", "5m", "15m", "60m"];

export interface PaneSettings {
  instrument: Instrument | null;
  timeframe: ChartTimeframe;
  /** Chart type and price scale (C-2); older saved layouts have none and get the default. */
  style: ChartStyle;
}

export interface ChartLayoutState {
  layout: LayoutCount;
  active: number;
  panes: PaneSettings[];
  syncCrosshair: boolean;
}

export type LayoutLoadStatus = "ok" | "empty" | "version" | "corrupt";

export function defaultLayout(): ChartLayoutState {
  return {
    layout: 1,
    active: 0,
    panes: DEFAULT_TIMEFRAMES.map((timeframe) => ({ instrument: null, timeframe, style: DEFAULT_STYLE })),
    syncCrosshair: false,
  };
}

export function isLayoutCount(value: unknown): value is LayoutCount {
  return value === 1 || value === 2 || value === 4;
}

/**
 * Changes the number of charts. Existing pane settings are never touched; a newly shown pane with no
 * instrument starts on the first pane's instrument (at its own timeframe), so it is not blank.
 */
export function setLayout(state: ChartLayoutState, layout: LayoutCount): ChartLayoutState {
  const lead = state.panes[0]?.instrument ?? null;
  const panes = state.panes.map((pane, index) => (index < layout && pane.instrument === null && lead !== null ? { ...pane, instrument: lead } : pane));
  return { ...state, layout, panes, active: state.active < layout ? state.active : 0 };
}

export function setActive(state: ChartLayoutState, index: number): ChartLayoutState {
  return Number.isInteger(index) && index >= 0 && index < state.layout ? { ...state, active: index } : state;
}

function mapPane(state: ChartLayoutState, index: number, change: (pane: PaneSettings) => PaneSettings): ChartLayoutState {
  if (index < 0 || index >= state.panes.length) return state;
  return { ...state, panes: state.panes.map((pane, i) => (i === index ? change(pane) : pane)) };
}

export function setPaneInstrument(state: ChartLayoutState, index: number, instrument: Instrument): ChartLayoutState {
  return mapPane(state, index, (pane) => ({ ...pane, instrument }));
}

export function setPaneTimeframe(state: ChartLayoutState, index: number, timeframe: ChartTimeframe): ChartLayoutState {
  return mapPane(state, index, (pane) => ({ ...pane, timeframe }));
}

export function setPaneStyle(state: ChartLayoutState, index: number, style: ChartStyle): ChartLayoutState {
  return mapPane(state, index, (pane) => ({ ...pane, style }));
}

export function setSyncCrosshair(state: ChartLayoutState, on: boolean): ChartLayoutState {
  return { ...state, syncCrosshair: on };
}

/** The panes that are on screen. */
export function visiblePanes(state: ChartLayoutState): { index: number; pane: PaneSettings }[] {
  return state.panes.slice(0, state.layout).map((pane, index) => ({ index, pane }));
}

function isTimeframe(value: unknown): value is ChartTimeframe {
  return isChartTimeframe(value);
}

/** Another version, broken JSON or an unusable shape gives the default layout; a bad pane falls back to its default. */
export function loadChartLayout(storage: Pick<Storage, "getItem">): { state: ChartLayoutState; status: LayoutLoadStatus } {
  const raw = storage.getItem(CHART_LAYOUT_KEY);
  if (raw === null) return { state: defaultLayout(), status: "empty" };
  try {
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) return { state: defaultLayout(), status: "corrupt" };
    const p = parsed as { version?: unknown; layout?: unknown; active?: unknown; panes?: unknown; syncCrosshair?: unknown };
    if (p.version !== CHART_LAYOUT_VERSION) return { state: defaultLayout(), status: "version" };
    if (!isLayoutCount(p.layout) || !Array.isArray(p.panes)) return { state: defaultLayout(), status: "corrupt" };
    const base = defaultLayout();
    const panes = base.panes.map((fallback, i) => {
      const saved: unknown = (p.panes as unknown[])[i];
      if (typeof saved !== "object" || saved === null) return fallback;
      const entry = saved as { instrument?: unknown; timeframe?: unknown; style?: unknown };
      return {
        instrument: isInstrument(entry.instrument) ? entry.instrument : null,
        timeframe: isTimeframe(entry.timeframe) ? entry.timeframe : fallback.timeframe,
        style: readChartStyle(entry.style),
      };
    });
    const active = typeof p.active === "number" && Number.isInteger(p.active) && p.active >= 0 && p.active < p.layout ? p.active : 0;
    return { state: { layout: p.layout, active, panes, syncCrosshair: p.syncCrosshair === true }, status: "ok" };
  } catch {
    return { state: defaultLayout(), status: "corrupt" };
  }
}

/** Puts `instrument` on the active pane of the saved layout, for "open on chart" from another screen. */
export function openOnChart(storage: Pick<Storage, "getItem" | "setItem">, instrument: Instrument): boolean {
  const { state } = loadChartLayout(storage);
  return saveChartLayout(storage, setPaneInstrument(state, state.active, instrument));
}

/** Returns false when the browser refuses the write. */
export function saveChartLayout(storage: Pick<Storage, "setItem">, state: ChartLayoutState): boolean {
  try {
    storage.setItem(CHART_LAYOUT_KEY, JSON.stringify({ version: CHART_LAYOUT_VERSION, ...state }));
    return true;
  } catch {
    return false;
  }
}
