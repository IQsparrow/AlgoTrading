import { apiRequest } from "./client";
import type { FeedInstrument, FeedStatus } from "./orderflowFeed";

/** Replays of recorded OrderFlow data (docs/orderflow/API_DESIGN.md §2). They never touch the live feed. */
export interface ReplayDay {
  /** The day in India, as 2026-12-25. */
  day: string;
  instrument_id: string;
  symbol: string;
  source: string;
  simulated: boolean;
  from: string;
  to: string;
  /** The parts of the day that were recorded. */
  recorded: [string, string][];
}

export const REPLAY_SPEEDS = [1, 2, 5, 10, 30, 60] as const;
export type ReplaySpeed = (typeof REPLAY_SPEEDS)[number];

export interface ReplayState {
  id: string;
  instrument: FeedInstrument;
  from: string;
  to: string;
  /** The moment on screen; null until the first one is loaded. */
  at: string | null;
  status: FeedStatus;
  reason: string;
  playing: boolean;
  speed: ReplaySpeed;
  loading: boolean;
  ended: boolean;
  error: string;
  /** The last space without data that was jumped over. */
  skipped: [string, string] | null;
}

const BASE = "/api/v1/orderflow/replays";
export const replayPath = (id: string) => `${BASE}/${encodeURIComponent(id)}`;

export const getReplayDays = (signal?: AbortSignal) => apiRequest<{ days: ReplayDay[] }>(`${BASE}/days`, { signal }).then((body) => body.days);
export const openReplay = (day: ReplayDay, at: string) =>
  apiRequest<ReplayState>(BASE, { method: "POST", body: JSON.stringify({ instrument_id: day.instrument_id, from: day.from, to: day.to, at }) });
export const getReplay = (id: string, signal?: AbortSignal) => apiRequest<ReplayState>(replayPath(id), { signal });
export const changeReplay = (id: string, change: { playing?: boolean; speed?: ReplaySpeed; at?: string }) =>
  apiRequest<ReplayState>(replayPath(id), { method: "PATCH", body: JSON.stringify(change) });
export const closeReplay = (id: string) => apiRequest<{ closed: boolean }>(replayPath(id), { method: "DELETE" });
