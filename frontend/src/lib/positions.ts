import type { BacktestTrade, ReportPosition, TradeLeg } from "../api/types";

/** Pure helpers for runs that number their positions: partial exits and multi-leg options (D111). Every field is optional. */

export interface PositionGroup {
  position: ReportPosition;
  trades: BacktestTrade[];
}

/** Each position with its trade rows, in position order. A row number the trade list does not hold is left out. */
export function groupPositions(positions: ReportPosition[] | undefined, trades: BacktestTrade[]): PositionGroup[] {
  if (!positions || positions.length === 0) return [];
  const bySeq = new Map(trades.map((t) => [t.seq, t]));
  return positions.map((position) => ({
    position,
    trades: position.rows.flatMap((seq) => {
      const trade = bySeq.get(seq);
      return trade ? [trade] : [];
    }),
  }));
}

export const tradeLegs = (trade: BacktestTrade): TradeLeg[] => trade.costs_json.legs ?? [];

const STRUCTURE_LABEL = { NET_DEBIT: "Net debit", NET_CREDIT: "Net credit" } as const;

/** "Net debit" or "Net credit" for a multi-leg row; null for any other row. */
export const structureLabel = (trade: BacktestTrade): string | null =>
  trade.costs_json.structure ? STRUCTURE_LABEL[trade.costs_json.structure] : null;

/** "Partial exit 1" and the other reasons as sentences. */
export function positionReason(reason: string): string {
  const text = reason.trim();
  return text === "" ? "--" : text.charAt(0).toUpperCase() + text.slice(1);
}

const NOTE_PREFIXES = ["PARTIAL_EXIT", "REAL_PREMIUM"];

/** Skipped signals the two features explain: a partial-exit step left out, or an entry with no real premium. */
export function featureSkips(skipped: { ts: string; reason: string }[]): { ts: string; reason: string }[] {
  return skipped.filter((s) => NOTE_PREFIXES.some((p) => s.reason.startsWith(p)));
}

/** "3 positions, 5 rows" beside the metrics, which count rows. */
export function positionsSummary(positions: number, rows: number): string {
  return `${positions} position${positions === 1 ? "" : "s"} · ${rows} trade row${rows === 1 ? "" : "s"}`;
}
