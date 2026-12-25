import type { FeedStatus, FlowInterval, ProfileInterval } from "../../api/orderflowFeed";
import type { PaperRun, RunStatus } from "../../api/orderflowPaper";
import { formatMoney } from "../../lib/format";
import { istClock, istDay } from "../../lib/orderflow";
import type { PillTone } from "../../lib/shell";

export const signed = (text: string) => (Number(text) > 0 ? `+${text}` : text.replace("-", "−"));
export const toneOf = (text: string) => (Number(text) > 0 ? "up" : Number(text) < 0 ? "down" : "");
export const ms = (value: number | null) => (value === null ? "–" : `${value.toLocaleString("en-IN")} ms`);
export const price = (value: string | null | undefined) => (value == null ? "–" : formatMoney(value));
export const sideText = (side: "BUY" | "SELL") => <span className={side === "BUY" ? "up" : "down"}>{side === "BUY" ? "Buy" : "Sell"}</span>;
/** Money with its sign: +12.30 or −4.05. */
export const amount = (value: string | null) => (value === null ? "–" : signed(formatMoney(value)));
/** A share as a percentage: 0.0123 is 1.23 %. */
export const percent = (value: string | null) => (value === null ? "–" : `${(Number(value) * 100).toFixed(2).replace("-", "−")} %`);
export const INTERVAL_NAMES: Record<FlowInterval, string> = {
  "1s": "1 second", "5s": "5 seconds", "15s": "15 seconds", "30s": "30 seconds", "1m": "1 minute", "3m": "3 minutes", "5m": "5 minutes", "15m": "15 minutes", "30m": "30 minutes", "1h": "1 hour",
};
export const BAR_MS: Record<ProfileInterval, number> = { "1m": 60_000, "3m": 180_000, "5m": 300_000, "15m": 900_000, "30m": 1_800_000, "1h": 3_600_000 };
export const FEED_STATUS: Record<FeedStatus, { text: string; tone: PillTone }> = {
  STOPPED: { text: "Stopped", tone: "grey" },
  CONNECTING: { text: "Connecting", tone: "amber" },
  RESYNCING: { text: "Rebuilding the book", tone: "amber" },
  GAP_DETECTED: { text: "Gap found", tone: "amber" },
  VALID: { text: "Valid", tone: "green" },
  STALE: { text: "Not updating", tone: "amber" },
  DISCONNECTED: { text: "Disconnected", tone: "red" },
};
export const RUN_STATUS: Record<RunStatus, { text: string; tone: PillTone }> = {
  running: { text: "Running", tone: "green" },
  closing: { text: "Closing", tone: "amber" },
  ended: { text: "Finished", tone: "grey" },
  cancelled: { text: "Stopped early", tone: "grey" },
  failed: { text: "Failed", tone: "red" },
};
/** The time a run covers. */
export function periodOf(run: PaperRun): string {
  const until = run.to ?? run.ended_at;
  const from = `${istDay(run.from)}, ${istClock(run.from)}`;
  if (until === null) return `since ${from}`;
  return `${from} to ${istDay(until) === istDay(run.from) ? "" : `${istDay(until)}, `}${istClock(until)}`;
}
/** How long something lasted: 45 s, 12 min, 3 h 5 min. */
export function lasted(seconds: number): string {
  if (seconds < 60) return `${seconds} s`;
  const minutes = Math.round(seconds / 60);
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}
