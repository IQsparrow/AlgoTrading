import type { Mt5TlbOverlay, Mt5TlbParams } from "../api/mt5";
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
  /** Draw the trendlines. Off keeps the markers only. */
  lines: boolean;
  /** Draw the B, S, TP, SL, X and CLOSE markers. */
  markers: boolean;
  /** Show only from this time: "YYYY-MM-DDTHH:mm" in IST, or "" for the oldest loaded bar. */
  from: string;
  /** Show only up to this time, same form, or "" for the newest bar. */
  to: string;
}

export const DEFAULT_TLB: TlbSettings = {
  on: false, swing_length: 5, retest_bars: 20, direction: "both", stop_buffer_ticks: 0, risk_reward: "2", max_bars_in_trade: 0,
  lines: true, markers: true, from: "", to: "",
};

/** The server reads at least this many bars, and never more than its own limit. */
export const TLB_BARS_MIN = 1500;
export const TLB_BARS_MAX = 20000;
const TLB_BARS_STEP = 500;
const IST_INPUT = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/;

export const RESISTANCE_COLOR = "--wait";
export const SUPPORT_COLOR = "--up";
const GREEN = "--up";
const RED = "--down";
const ORANGE = "--wait";
const SILVER = "--muted";

export const tlbKey = (userId: string, connectionId: string): string => `algo.mt5Tlb.v1.${userId}.${connectionId}`;
/** The Indian chart keeps one set of settings for this browser. */
export const INDIA_TLB_KEY = "algo.indiaTlb.v1";

/** A date-time field value (IST wall clock) as a UTC instant, or null when empty or not a time. */
export function istInputToIso(text: string): string | null {
  if (!IST_INPUT.test(text)) return null;
  const at = new Date(`${text}:00+05:30`);
  return Number.isNaN(at.getTime()) ? null : at.toISOString();
}

/** The first thing wrong with the From and To times, or null. */
export function checkTlbRange(s: Pick<TlbSettings, "from" | "to">): string | null {
  const from = istInputToIso(s.from);
  const to = istInputToIso(s.to);
  if (s.from !== "" && from === null) return "From must be a date and time.";
  if (s.to !== "" && to === null) return "To must be a date and time.";
  if (from !== null && to !== null && from >= to) return "From must be earlier than To.";
  return null;
}

/**
 * What to ask the server for: every bar the chart has loaded (so lines run from the oldest bar to the newest),
 * never past the replay cursor, and only from the chosen From time. Null when To is before the first thing on screen.
 */
export function tlbWindow(s: Pick<TlbSettings, "from" | "to">, cursorIso: string, barCount: number): { to: string; from?: string; bars: number } {
  const to = istInputToIso(s.to);
  const from = istInputToIso(s.from);
  const end = to !== null && to < cursorIso ? to : cursorIso;
  const bars = Math.min(TLB_BARS_MAX, Math.max(TLB_BARS_MIN, Math.ceil(barCount / TLB_BARS_STEP) * TLB_BARS_STEP));
  return from !== null && from < end ? { to: end, from, bars } : { to: end, bars };
}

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
    const merged: TlbSettings = {
      ...DEFAULT_TLB, ...parsed, on: parsed.on === true, lines: parsed.lines !== false, markers: parsed.markers !== false,
      from: typeof parsed.from === "string" ? parsed.from : "", to: typeof parsed.to === "string" ? parsed.to : "",
    };
    if (checkTlb(merged) !== null) return DEFAULT_TLB;
    return checkTlbRange(merged) === null ? merged : { ...merged, from: "", to: "" };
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

/** The settings in a chart address: swing,retest,direction,buffer,risk_reward,max_bars. */
export function encodeTlb(s: Mt5TlbParams): string {
  return [s.swing_length, s.retest_bars, s.direction, s.stop_buffer_ticks, s.risk_reward, s.max_bars_in_trade].join(",");
}

export function decodeTlb(text: string | null): TlbSettings | null {
  if (text === null) return null;
  const [swing, retest, direction, buffer, rr, maxBars] = text.split(",");
  const settings: TlbSettings = {
    ...DEFAULT_TLB, on: true, swing_length: Number(swing), retest_bars: Number(retest), direction: direction as TlbSettings["direction"],
    stop_buffer_ticks: Number(buffer), risk_reward: rr ?? "", max_bars_in_trade: Number(maxBars),
  };
  return checkTlb(settings) === null ? settings : null;
}

interface Lane {
  side: "long" | "short";
  dashed: boolean;
  end: number;
  data: LinePoint[];
}

/** The stretch from the end of one line to the start of the next in the same chart series is drawn in this. */
const UNSEEN = "transparent";

/**
 * Every line the model drew over the loaded bars, oldest to newest, dashed once it was broken, dropped or used.
 * Lines of one side and one style that do not overlap share a chart series: the chart colours each stretch by
 * its starting point, so a line's end point is marked unseen and the jump to the next line does not show.
 * A long history then needs a handful of series instead of one per line.
 */
export function tlbLines(overlay: Mt5TlbOverlay | null, bars: Bar[]): OverlayLine[] {
  if (overlay === null || bars.length === 0) return [];
  const first = Number(bars[0].time);
  const last = Number(bars[bars.length - 1].time);
  const lanes: Lane[] = [];
  const segments = overlay.segments
    .filter((s) => s.to_epoch >= first && s.from_epoch <= last && s.to_epoch > s.from_epoch)
    .sort((a, b) => a.from_epoch - b.from_epoch);
  for (const s of segments) {
    const points: LinePoint[] = [
      { time: s.from_epoch as LinePoint["time"], value: Number(s.from_price) },
      { time: s.to_epoch as LinePoint["time"], value: Number(s.to_price), color: UNSEEN },
    ];
    const lane = lanes.find((l) => l.side === s.side && l.dashed === s.dashed && l.end < s.from_epoch);
    if (lane === undefined) {
      lanes.push({ side: s.side, dashed: s.dashed, end: s.to_epoch, data: points });
    } else {
      lane.data.push(...points);
      lane.end = s.to_epoch;
    }
  }
  return lanes.map((lane, i): OverlayLine => ({
    key: `tlb:${lane.side}:${lane.dashed ? "dashed" : "solid"}:${i}`,
    // No title: a title puts a label on the price scale for every series.
    title: "",
    color: lane.side === "long" ? RESISTANCE_COLOR : SUPPORT_COLOR,
    data: lane.data,
    dashed: lane.dashed,
  }));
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
