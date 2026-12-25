import { apiRequest } from "./client";

export type Importance = "low" | "medium" | "high";

/** One event as typed or shown: values are decimal strings; a time is a date, or a date and time with its zone. */
export interface NewsFields {
  title: string;
  summary: string;
  category: string;
  status: string;
  importance: Importance;
  country: string;
  currency: string;
  scheduled_at: string | null;
  occurred_at: string | null;
  actual: string | null;
  consensus: string | null;
  previous: string | null;
  unit: string;
  source_name: string;
  source_url: string;
}

export interface NewsEvent extends NewsFields {
  id: string;
  version: number;
  known_at: string;
  origin: "manual" | "import";
  /** Recorded more than a day after it happened. */
  backfilled: boolean;
}

export interface NewsEventDetail extends NewsEvent {
  history: NewsEvent[];
}

export interface NewsImport {
  dry_run: boolean;
  already_imported: boolean;
  rows: number;
  created: number;
  changed: number;
  unchanged: number;
  preview: { line: number; action: "created" | "changed" | "unchanged"; title: string }[];
}

export interface NewsFilters {
  importance?: string;
  category?: string;
  currency?: string;
  from?: string;
}

export function listNews(filters: NewsFilters = {}): Promise<{ items: NewsEvent[]; total: number }> {
  const query = new URLSearchParams({ limit: "200" });
  for (const [name, value] of Object.entries(filters)) if (value) query.set(name, value);
  return apiRequest(`/api/v1/news/events?${query.toString()}`);
}

export function getNewsEvent(id: string): Promise<NewsEventDetail> {
  return apiRequest(`/api/v1/news/events/${encodeURIComponent(id)}`);
}

export function createNewsEvent(clientRef: string, fields: NewsFields): Promise<NewsEventDetail> {
  return apiRequest("/api/v1/news/events", { method: "POST", body: JSON.stringify({ client_ref: clientRef, ...fields }) });
}

export function correctNewsEvent(id: string, fields: NewsFields): Promise<NewsEventDetail> {
  return apiRequest(`/api/v1/news/events/${encodeURIComponent(id)}/versions`, { method: "POST", body: JSON.stringify(fields) });
}

export function importNews(file: File, dryRun: boolean): Promise<NewsImport> {
  const body = new FormData();
  body.append("file", file);
  return apiRequest(`/api/v1/news/import?dry_run=${dryRun}`, { method: "POST", body });
}
