import { apiRequest } from "./client";
import type { IndicatorResponse, Timeframe } from "./types";

/**
 * Fetch one indicator. `toIso` is the last bar included (the replay cursor when replaying),
 * so the server never computes with bars after it.
 */
export function fetchIndicator(
  instrumentId: string,
  timeframe: Timeframe,
  name: string,
  query: Record<string, string>,
  toIso?: string,
): Promise<IndicatorResponse> {
  const params = new URLSearchParams({ instrument_id: instrumentId, timeframe, name, ...query });
  if (toIso) {
    params.set("to", toIso);
  }
  return apiRequest<IndicatorResponse>(`/api/v1/indicators?${params.toString()}`);
}
