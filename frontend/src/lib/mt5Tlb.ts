import type { Mt5TlbOverlay, Mt5TlbParams, Mt5TlbQuery, Mt5Timeframe } from "../api/mt5";
import type { Bar } from "./candles";
import type { LinePoint, OverlayLine } from "./indicators";
import type { SignalMarker } from "./signals";

/**
 * The Trendline Breaker overlay (docs/29 section 14). The model runs on the server over stored closed bars;
 * everything here only checks the settings, remembers them and turns the server's answer into chart lines and
 * markers. Prices are drawn as numbers because a chart needs them; no price is ever calculated from them.
 */
export interface TlbSettings extends Mt5TlbParams {
  on: boolean;
}

export const DEFAULT_TLB: TlbSettings = {
  on: false, swing_length: 5, retest_bars: 20, direction: "both", stop_buffer_ticks: 0, risk_reward: "2", max_bars_in_trade: 0,
};

export const RESISTANCE_COLOR = "#f59e0b";
export const SUPPORT_COLOR = "#14b8a6";
const MAX_SEGMENTS = 150;
const GREEN = "#26a69a";
const RED = "#ef5350";
const ORANGE = "#f59e0b";
const SILVER = "#9ca3af";

export const tlbKey = (userId: string, connectionId: string): string => `algo.mt5Tlb.v1.${userId}.${connectionId}`;

const whole = (value: unknown, low: number, high: number): value is number =>
  typeof value === "number" && Number.isInteger(value) && value >= low && value <= high;

/** The first thing wrong with the settings, or null. */
export function checkTlb(s: Mt5TlbParams): string | null {
  if (!whole(s.swing_length, 1, 100)) return "Swing length must be a whole number from 1 to 100.";
  if (!whole(s.retest_bars, 1, 1000)) return "Retest window must be a whole number from 1 to 1000.";
  if (!["both", "long", "short"].includes(s.direction)) return "Direction must be both, long or short.";
  if (!whole(s.stop_buffer_ticks, 0, 100000)) return "Stop buffer must be a whole number of ticks, 0 or more.";
  if (!/^\d+(\.\d+)?$/.test(s.risk_reward) || Number(s.risk_reward) <= 0 || Number(s.risk_reward) > 100) return "Risk:reward must be more than 0 and at most 100.";
  if (!whole(s.max_bars_in_trade, 0, 100000)) return "Max bars in trade must be a whole number, 0 for none.";
  return null;
}

export function loadTlb(storage: Pick<Storage, "getItem">, key: string): TlbSettings {
  try {
    const raw = storage.getItem(key);
    if (raw === null) return DEFAULT_TLB;
    const parsed = JSON.parse(raw) as Partial<TlbSettings>;
    const merged: TlbSettings = { ...DEFAULT_TLB, ...parsed, on: parsed.on === true };
    return checkTlb(merged) === null ? merged : DEFAULT_TLB;
  } catch {
    return DEFAULT_TLB;
  }
}

export function saveTlb(storage: Pick<Storage, "setItem">, key: string, settings: TlbSettings): void {
  try {
    storage.setItem(key, JSON.stringify(settings));
  } catch {
    // A full or blocked store only means the settings are not remembered.
  }
}

export function tlbQuery(s: Mt5TlbParams, symbol: string, timeframe: Mt5Timeframe): Omit<Mt5TlbQuery, "to" | "bars"> {
  return {
    symbol, timeframe, swing_length: s.swing_length, retest_bars: s.retest_bars, direction: s.direction,
    stop_buffer_ticks: s.stop_buffer_ticks, risk_reward: s.risk_reward, max_bars_in_trade: s.max_bars_in_trade,
  };
}

/** The settings in a chart address: swing,retest,direction,buffer,risk_reward,max_bars. */
export function encodeTlb(s: Mt5TlbParams): string {
  return [s.swing_length, s.retest_bars, s.direction, s.stop_buffer_ticks, s.risk_reward, s.max_bars_in_trade].join(",");
}

export function decodeTlb(text: string | null): TlbSettings | null {
  if (text === null) return null;
  const [swing, retest, direction, buffer, rr, maxBars] = text.split(",");
  const settings: TlbSettings = {
    on: true, swing_length: Number(swing), retest_bars: Number(retest), direction: direction as TlbSettings["direction"],
    stop_buffer_ticks: Number(buffer), risk_reward: rr ?? "", max_bars_in_trade: Number(maxBars),
  };
  return checkTlb(settings) === null ? settings : null;
}

/** The lines: one two-point series for each line the model drew, dashed once it was broken, dropped or used. */
export function tlbLines(overlay: Mt5TlbOverlay | null, bars: Bar[]): OverlayLine[] {
  if (overlay === null || bars.length === 0) return [];
  const first = Number(bars[0].time);
  const last = Number(bars[bars.length - 1].time);
  return overlay.segments
    .filter((s) => s.to_epoch >= first && s.from_epoch <= last && s.to_epoch > s.from_epoch)
    .slice(-MAX_SEGMENTS)
    .map((s, i): OverlayLine => {
      const data: LinePoint[] = [
        { time: s.from_epoch as LinePoint["time"], value: Number(s.from_price) },
        { time: s.to_epoch as LinePoint["time"], value: Number(s.to_price) },
      ];
      return {
        key: `tlb:${i}`,
        title: s.side === "long" ? "TLB resistance" : "TLB support",
        color: s.side === "long" ? RESISTANCE_COLOR : SUPPORT_COLOR,
        data,
        dashed: s.dashed,
      };
    });
}

/** B, S, TP, SL, X and CLOSE as in the source, only on bars that are loaded (a replay never shows a later one). */
export function tlbMarkers(overlay: Mt5TlbOverlay | null, bars: Bar[]): SignalMarker[] {
  if (overlay === null) return [];
  const times = new Set(bars.map((b) => Number(b.time)));
  const out: SignalMarker[] = [];
  for (const e of overlay.markers) {
    if (!times.has(e.epoch) || e.marker === null) continue;
    const long = e.side === "long";
    switch (e.marker) {
      case "B":
        out.push({ time: e.epoch, position: "belowBar", color: GREEN, shape: "arrowUp", text: "B" });
        break;
      case "S":
        out.push({ time: e.epoch, position: "aboveBar", color: RED, shape: "arrowDown", text: "S" });
        break;
      case "TP":
        out.push({ time: e.epoch, position: long ? "aboveBar" : "belowBar", color: GREEN, shape: long ? "arrowUp" : "arrowDown", text: "TP" });
        break;
      case "SL":
        out.push({ time: e.epoch, position: long ? "belowBar" : "aboveBar", color: RED, shape: long ? "arrowDown" : "arrowUp", text: "SL" });
        break;
      case "X":
        out.push({ time: e.epoch, position: long ? "belowBar" : "aboveBar", color: ORANGE, shape: "circle", text: "X" });
        break;
      case "CLOSE":
        out.push({ time: e.epoch, position: "aboveBar", color: SILVER, shape: "square", text: "CLOSE" });
        break;
    }
  }
  return out.sort((a, b) => a.time - b.time);
}
