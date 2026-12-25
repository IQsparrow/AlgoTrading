import type { NewsEvent, NewsFields } from "../api/news";
import { formatIstDate, formatIstTime } from "./format";

const label = (value: string): string => (value.charAt(0).toUpperCase() + value.slice(1)).replace(/_/g, " ");

export const CATEGORY_OPTIONS = [
  "economic_release", "rate_decision", "cb_speech", "policy_statement", "scheduled_event", "earnings", "guidance", "corporate_action",
  "exchange_notice", "regulatory", "government", "budget", "geopolitics", "commodity_supply", "breaking",
].map((value) => ({ value, label: value === "cb_speech" ? "Central bank speech" : label(value) }));
export const STATUS_OPTIONS = ["scheduled", "released", "reported", "official", "unverified", "cancelled"].map((value) => ({ value, label: label(value) }));
export const IMPORTANCE_OPTIONS = ["high", "medium", "low"].map((value) => ({ value, label: label(value) }));
export const categoryLabel = (value: string): string => CATEGORY_OPTIONS.find((o) => o.value === value)?.label ?? label(value);
export const statusLabel = (value: string): string => label(value);

const IST_OFFSET_MS = 5.5 * 60 * 60 * 1000; // India has no daylight saving
const dateOnly = (value: string): boolean => value.length === 10;

/** An API time as the form shows it: a date, and an IST time when one is known. */
export function toIstParts(value: string | null): { date: string; time: string } {
  if (value === null) return { date: "", time: "" };
  if (dateOnly(value)) return { date: value, time: "" };
  const shifted = new Date(Date.parse(value) + IST_OFFSET_MS).toISOString();
  return { date: shifted.slice(0, 10), time: shifted.slice(11, 16) };
}

/** What the form sends. Left untouched, the original value goes back as it was, seconds included. */
export function fromIstParts(date: string, time: string, original: string | null): string | null {
  const before = toIstParts(original);
  if (original !== null && before.date === date && before.time === time) return original;
  if (date === "") return null;
  return time === "" ? date : `${date}T${time}:00+05:30`;
}

/** "15 Dec 2026, 19:00 IST", or the date alone when no time is known. */
export function eventWhen(event: Pick<NewsEvent, "scheduled_at" | "occurred_at">): { text: string; utc: string } {
  const value = event.occurred_at ?? event.scheduled_at ?? "";
  if (value === "") return { text: "—", utc: "" };
  if (dateOnly(value)) return { text: formatIstDate(value), utc: "Date only" };
  return { text: `${formatIstDate(value)}, ${formatIstTime(value).slice(0, 5)} IST`, utc: value };
}

export function withUnit(value: string | null, unit: string): string {
  if (value === null) return "—";
  if (unit === "") return value;
  return unit === "%" ? `${value}%` : `${value} ${unit}`;
}

export const emptyFields = (): NewsFields => ({
  title: "", summary: "", category: "economic_release", status: "scheduled", importance: "medium", country: "", currency: "",
  scheduled_at: null, occurred_at: null, actual: null, consensus: null, previous: null, unit: "", source_name: "", source_url: "",
});

/** The editable part of an event, without what the server adds. */
export function fieldsOf(event: NewsFields): NewsFields {
  return Object.fromEntries(Object.keys(emptyFields()).map((key) => [key, event[key as keyof NewsFields]])) as unknown as NewsFields;
}
