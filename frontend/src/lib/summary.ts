import { enumLabel } from "./format";
import type { DailySummaryAccount } from "../api/types";

export const SUMMARY_MODES = [
  { value: "paper-live", label: "Live paper" },
  { value: "paper", label: "Paper (manual steps)" },
  { value: "all", label: "All" },
] as const;

/** The day before or after a YYYY-MM-DD date. Calendar arithmetic only, so no time zone applies. */
export function shiftDay(day: string, delta: number): string {
  const [year, month, date] = day.split("-").map(Number);
  const moved = new Date(Date.UTC(year ?? 1970, (month ?? 1) - 1, (date ?? 1) + delta));
  return moved.toISOString().slice(0, 10);
}

/** There is nothing to summarise for a day that has not happened yet. */
export function isFutureDay(day: string, today: string): boolean {
  return day > today;
}

/** Past days have no mark, so their unrealized P&L is not known; show that, not zero. */
export function unrealizedCell(account: Pick<DailySummaryAccount, "unrealized_pnl">): string {
  return account.unrealized_pnl === null ? "--" : account.unrealized_pnl;
}

export function unrealizedHint(account: Pick<DailySummaryAccount, "unrealized_pnl">): string {
  return account.unrealized_pnl === null ? "A past day has no mark price" : "";
}

/** "Feed halt x2" for repeats, the bare rule for one. */
export function riskEventLabel(event: { rule: string; count: number }): string {
  const rule = enumLabel(event.rule);
  return event.count > 1 ? `${rule} x${event.count}` : rule;
}

/** One line for the table cell; "none" when the day was quiet. */
export function riskEventsText(events: DailySummaryAccount["risk_events"]): string {
  return events.length === 0 ? "none" : events.map(riskEventLabel).join(", ");
}

/** "3 (2 won, 1 lost)" so a flat trade shows up as the difference. */
export function tradesText(account: Pick<DailySummaryAccount, "trades" | "wins" | "losses">): string {
  return `${account.trades} (${account.wins} won, ${account.losses} lost)`;
}

export function emptyMessage(mode: string): string {
  return mode === "paper-live"
    ? "No account has a live-paper deployment. Try the All filter."
    : "No account to summarise.";
}
