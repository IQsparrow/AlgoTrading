import { apiRequest } from "./client";
import type { Mt5TlbOverlay, Mt5TlbParams } from "./mt5";
import type { ChartTimeframe } from "./types";

/**
 * Trendline Breaker over an Indian instrument's stored bars: the same server model as the MT5 chart.
 * `to` is the last bar included (the replay cursor when replaying), so nothing later is read.
 */
export function fetchTlbOverlay(
  instrumentId: string,
  timeframe: ChartTimeframe,
  request: Mt5TlbParams & { to: string; from?: string; bars: number },
): Promise<Mt5TlbOverlay> {
  const params = new URLSearchParams({ instrument_id: instrumentId, timeframe });
  for (const [key, value] of Object.entries(request)) {
    if (value !== undefined) params.set(key, String(value));
  }
  return apiRequest<Mt5TlbOverlay>(`/api/v1/models/trendline-breaker?${params.toString()}`);
}
