import type { SignalAction, SignalToken } from "../api/paper";
import type { PaperDeployment, PaperSignal, StrategySignal } from "../api/types";
import type { BadgeVariant } from "../components/ui/Badge";
import type { Bar } from "./candles";

export const SIGNAL_UP = "#26a69a";
export const SIGNAL_DOWN = "#ef5350";

export interface SignalMarker {
  /** UTC seconds, equal to a loaded bar's time. */
  time: number;
  position: "aboveBar" | "belowBar";
  color: string;
  shape: "arrowUp" | "arrowDown" | "circle" | "square";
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

export const TIMING_NOTE = "A signal is decided when the current bar closes and fills at the next bar's open.";
export const RULES_NOTE =
  "The strategy's entry and exit rules are not used. Its timeframe, session, sizing, stop and target still apply, and every risk check still runs.";

export const SIGNAL_ACTIONS: { action: SignalAction; label: string }[] = [
  { action: "ENTER_LONG", label: "Enter long" },
  { action: "ENTER_SHORT", label: "Enter short" },
  { action: "EXIT", label: "Exit" },
];

export function signalConfirm(action: SignalAction, instrument: string): { title: string; consequence: string } {
  const label = SIGNAL_ACTIONS.find((a) => a.action === action)?.label ?? action;
  return {
    title: `${label} on ${instrument}?`,
    consequence: `This sends a paper ${action} signal. ${TIMING_NOTE} Risk checks still run; no real order is placed.`,
  };
}

/** An IST wall-clock time from a datetime-local input, as the aware timestamp the API wants; null when empty or malformed. */
export function signalAtIso(local: string): string | null {
  const m = /^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2})$/.exec(local.trim());
  if (!m || Number(m[2]) > 23 || Number(m[3]) > 59) return null;
  return `${m[1]}T${m[2]}:${m[3]}:00+05:30`;
}

export const INDEX_HINT =
  "This is an index. One lot can cost more than a small account holds, so the risk checks may refuse entries with \"size below one lot or insufficient cash\".";

export function isIndexDeployment(deployment: Pick<PaperDeployment, "instrument">): boolean {
  return deployment.instrument?.segment === "IDX";
}

/** The line shown with a signal no stored bar can decide yet; null when it is not waiting or has no note. */
export function waitingLine(signal: Pick<PaperSignal, "waiting_for_bars" | "waiting_note">): string | null {
  return signal.waiting_for_bars === true && (signal.waiting_note ?? "").trim() !== "" ? (signal.waiting_note ?? "").trim() : null;
}

export function isOutsideSignal(deployment: Pick<PaperDeployment, "signal_source">): boolean {
  return deployment.signal_source === "external";
}

export function statusBadge(status: PaperSignal["status"]): BadgeVariant {
  if (status === "CONSUMED") return "reviewed";
  if (status === "PENDING") return "live-paper";
  return "status";
}

export function webhookUrl(origin: string, path: string): string {
  return `${origin.replace(/\/+$/, "")}${path}`;
}

/** The body a sender posts, formatted for copying. */
export function webhookBodyText(token: SignalToken): string {
  return JSON.stringify(token.body_example, null, 2);
}
