import type { ImportConfidence, ImportKind, ImportMarket, ImporterInfo } from "../api/strategyImport";
import type { BadgeVariant } from "../components/ui/Badge";
import { enumLabel } from "./format";
import { formatAsOf } from "./market";

export const CONFIDENCE: Record<ImportConfidence, { label: string; variant: BadgeVariant }> = {
  exact: { label: "Exact copy", variant: "reviewed" },
  high: { label: "High", variant: "reviewed" },
  medium: { label: "Medium", variant: "review" },
  low: { label: "Low — rules not known", variant: "review" },
  none: { label: "No draft", variant: "status" },
};

export const MARKET_LABEL: Record<ImportMarket, string> = { india: "Indian", forex: "Forex" };

const FILE_ACCEPT: Record<ImportKind, string> = { json: ".json,application/json", csv: ".csv,text/csv", text: ".txt,text/plain" };
const KIND_LABEL: Record<ImportKind, string> = { json: "JSON", csv: "CSV", text: "Text" };

export const kindLabel = (kind: ImportKind): string => KIND_LABEL[kind];

/** The file picker's accept list for the chosen kind. */
export const acceptFor = (kind: ImportKind): string => FILE_ACCEPT[kind];

/** The kind to start with: the importer's only kind, else its first. */
export function defaultKind(importer: ImporterInfo): ImportKind {
  return importer.kinds[0] ?? "text";
}

export function defaultMarket(importer: ImporterInfo): ImportMarket {
  return importer.markets.includes("india") ? "india" : importer.markets[0] ?? "india";
}

/** "20 KB" for a size in bytes; whole kilobytes, at least 1. */
export function sizeText(bytes: number): string {
  return bytes < 1024 ? `${bytes} bytes` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

/** The same extension test the picker's accept list implies; a wrong kind is the server's call, but a wrong file name is caught early. */
export function fileProblem(file: { name: string; size: number }, importer: ImporterInfo, kind: ImportKind): string | null {
  if (file.size > importer.max_bytes) return `This file is ${sizeText(file.size)}; the limit is ${sizeText(importer.max_bytes)}.`;
  const extension = /\.[^.]+$/.exec(file.name)?.[0].toLowerCase() ?? "";
  const accepted = FILE_ACCEPT[kind].split(",").filter((part) => part.startsWith("."));
  if (extension !== "" && !accepted.includes(extension)) return `Choose a ${accepted.join(" or ")} file for ${KIND_LABEL[kind]} content.`;
  return null;
}

/** Characters of text against the limit, counted as UTF-8 bytes like the server does. */
export function byteLength(text: string): number {
  return new TextEncoder().encode(text).length;
}

export interface SummaryRow {
  label: string;
  value: string;
}

const SUMMARY_LABELS: Record<string, string> = {
  rows: "Rows read", signals: "Signals", skipped_rows: "Rows skipped", by_action: "By action", first_ts: "First signal (IST)",
  last_ts: "Last signal (IST)", days: "Days", sides: "Sides", with_price: "Rows with a price", sessions: "Sessions",
};

const isTime = (key: string) => key === "first_ts" || key === "last_ts";

function valueText(key: string, value: unknown): string {
  if (value === null || value === undefined || value === "") return "--";
  if (typeof value === "string") return isTime(key) ? formatAsOf(value) : value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) return value.length === 0 ? "--" : value.map((v) => valueText(key, v)).join(", ");
  return Object.entries(value as Record<string, unknown>).map(([k, v]) => `${enumLabel(k)} ${valueText(k, v)}`).join(" · ");
}

/** The importer's summary as label and value rows, in the order sent. An empty summary gives no rows. */
export function summaryRows(summary: Record<string, unknown>): SummaryRow[] {
  return Object.entries(summary).map(([key, value]) => ({ label: SUMMARY_LABELS[key] ?? enumLabel(key), value: valueText(key, value) }));
}
