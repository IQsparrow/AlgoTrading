import { apiRequest } from "./client";
import type { FeedEvent, FeedHealth, FeedStatus } from "./orderflowFeed";

/** Recordings of the OrderFlow feed (docs/orderflow/API_DESIGN.md §2). */
export interface CurrentRecording {
  session_id: string;
  status: "recording" | "ended" | "failed";
  started_at: string;
  end_reason: string;
  /** Written to files so far. */
  rows: { depth: number; snapshot: number; trade: number };
  waiting: number;
  waiting_limit: number;
  stored_minutes: number;
  last_write_at: string | null;
  /** Why the database took nothing at the last try; the files go on. */
  error: string;
}

export interface Recording {
  id: string;
  instrument_id: string;
  source: string;
  simulated: boolean;
  status: "recording" | "ended" | "interrupted" | "failed";
  started_at: string;
  ended_at: string | null;
  end_reason: string;
  pinned: boolean;
  files: number;
  file_bytes: number;
  events: number;
  minutes: number;
  trades: number;
  book_seconds: number;
  faults: number;
}

export interface Recordings { on: boolean; current: CurrentRecording | null; recordings: Recording[] }

export interface DataHealth {
  feed: { running: boolean; status: FeedStatus; reason: string; health: FeedHealth | null };
  recording: { on: boolean; current: CurrentRecording | null };
  disk: { free_bytes: number; warn_below_bytes: number; stop_below_bytes: number; state: "ok" | "low" | "stop" };
  /** `database_bytes` is null when the database cannot say. */
  stored: { files: number; file_bytes: number; database_bytes: number | null };
  keep_days: { raw: number; heatmap: number; totals: number };
}

export type RecordingFault = Omit<FeedEvent, "seconds"> & { seconds: number | null };

const BASE = "/api/v1/orderflow";
const one = (id: string) => `${BASE}/recordings/${encodeURIComponent(id)}`;

export const getDataHealth = (signal?: AbortSignal) => apiRequest<DataHealth>(`${BASE}/health`, { signal });
export const getRecordings = (signal?: AbortSignal) => apiRequest<Recordings>(`${BASE}/recordings`, { signal });
export const switchRecording = (on: boolean) => apiRequest<Recordings>(`${BASE}/recordings${on ? "" : "/stop"}`, { method: "POST" });
export const pinRecording = (id: string, pinned: boolean) =>
  apiRequest<{ id: string; pinned: boolean }>(`${one(id)}/pin`, { method: "PUT", body: JSON.stringify({ pinned }) });
export const getRecordingFaults = (id: string, signal?: AbortSignal) =>
  apiRequest<{ faults: RecordingFault[] }>(`${one(id)}/faults`, { signal }).then((body) => body.faults);
