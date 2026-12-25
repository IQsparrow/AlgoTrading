import { getMt5Tlb, type Mt5Timeframe } from "../../api/mt5";
import type { TlbSettings } from "../../lib/mt5Tlb";
import { useTlbOverlay } from "../chart/useTlbOverlay";

/** The Trendline Breaker overlay of an MT5 symbol (bid prices). An empty symbol reads nothing. */
export function useMt5Tlb(connectionId: string, symbol: string, timeframe: Mt5Timeframe, cursor: string, barCount: number, settings: TlbSettings) {
  const seriesKey = symbol === "" ? "" : `${connectionId}|${symbol}|${timeframe}`;
  return useTlbOverlay(seriesKey, cursor, barCount, settings, (request) => getMt5Tlb(connectionId, { symbol, timeframe, ...request }));
}
