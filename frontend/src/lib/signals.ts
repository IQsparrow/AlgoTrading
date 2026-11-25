import type { StrategySignal } from "../api/types";
import type { Bar } from "./candles";

export const SIGNAL_UP = "#26a69a";
export const SIGNAL_DOWN = "#ef5350";

export interface SignalMarker {
  /** UTC seconds, equal to a loaded bar's time. */
  time: number;
  position: "aboveBar" | "belowBar";
  color: string;
  shape: "arrowUp" | "arrowDown";
  text: string;
}

/**
 * Maps strategy signals to chart markers. Signals on bars that are not loaded are dropped,
 * so markers only appear for bars the replay cursor has revealed.
 */
export function buildSignalMarkers(signals: StrategySignal[], bars: Bar[]): SignalMarker[] {
  const barTimes = new Set<number>(bars.map((b) => Number(b.time)));
  const markers: SignalMarker[] = [];
  for (const signal of signals) {
    const time = Math.floor(Date.parse(signal.ts) / 1000);
    if (Number.isNaN(time) || !barTimes.has(time)) {
      continue;
    }
    if (signal.type === "ENTER_LONG") {
      markers.push({ time, position: "belowBar", color: SIGNAL_UP, shape: "arrowUp", text: "ENTER" });
    } else if (signal.type === "ENTER_SHORT") {
      markers.push({ time, position: "aboveBar", color: SIGNAL_DOWN, shape: "arrowDown", text: "SHORT" });
    } else if (signal.type === "EXIT_SHORT") {
      markers.push({ time, position: "belowBar", color: SIGNAL_UP, shape: "arrowUp", text: "COVER" });
    } else {
      markers.push({ time, position: "aboveBar", color: SIGNAL_DOWN, shape: "arrowDown", text: "EXIT" });
    }
  }
  return markers.sort((a, b) => a.time - b.time);
}
