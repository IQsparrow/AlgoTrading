import { TIMEFRAMES, type ChartTimeframe, type MonthTimeframe, type Timeframe } from "../api/types";

/** Chart timeframes (C-2, D131, docs/16 section 7). Codes: "Nm" (1 to 375 minutes), "1d", "1w", "1mo", "3mo", "6mo", "12mo". */
const MONTHS: Record<MonthTimeframe, number> = { "1mo": 1, "3mo": 3, "6mo": 6, "12mo": 12 };

function monthsOf(code: string): number | null {
  return code in MONTHS ? MONTHS[code as MonthTimeframe] : null;
}
export const MAX_MINUTES = 375;
export const MAX_HOURS = 6;

export interface TimeframeGroup {
  label: string;
  items: ChartTimeframe[];
}

export const TIMEFRAME_GROUPS: readonly TimeframeGroup[] = [
  { label: "Minutes", items: ["1m", "2m", "3m", "4m", "5m", "10m", "15m", "25m", "30m", "45m", "75m", "125m"] },
  { label: "Hours", items: ["60m", "120m", "180m", "240m"] },
  { label: "Days", items: ["1d", "1w", "1mo", "3mo", "6mo", "12mo"] },
];

/** The quick row a new browser starts with. */
export const DEFAULT_FAVOURITES: ChartTimeframe[] = ["1m", "3m", "5m", "15m", "30m", "60m", "1d"];
export const FAVOURITES_KEY = "algo.chartTimeframes.favourites.v1";

const MINUTES = /^([1-9][0-9]{0,2})m$/;

/** Minutes in an intraday code, or null for daily and calendar codes and anything else. */
export function minutesOf(code: string): number | null {
  const match = MINUTES.exec(code);
  if (!match) return null;
  const minutes = Number(match[1]);
  return minutes >= 1 && minutes <= MAX_MINUTES ? minutes : null;
}

export function isChartTimeframe(value: unknown): value is ChartTimeframe {
  return typeof value === "string" && (value === "1d" || value === "1w" || monthsOf(value) !== null || minutesOf(value) !== null);
}

/** True for the timeframes stored in the database; the others are built on read. */
export function isStoredTimeframe(code: ChartTimeframe): code is Timeframe {
  return (TIMEFRAMES as readonly string[]).includes(code);
}

/** Button text: "5m", "1H", "2H", "1D", "1W", "1M". */
export function chartTimeframeLabel(code: ChartTimeframe): string {
  if (code === "1d") return "1D";
  if (code === "1w") return "1W";
  const months = monthsOf(code);
  if (months !== null) return `${months}M`;
  const minutes = minutesOf(code);
  if (minutes !== null && minutes % 60 === 0) return `${minutes / 60}H`;
  return code;
}

/** Spoken name for menus and screen readers: "25 minutes", "2 hours", "1 week". */
export function chartTimeframeName(code: ChartTimeframe): string {
  if (code === "1d") return "1 day";
  if (code === "1w") return "1 week";
  const months = monthsOf(code);
  if (months !== null) return months === 1 ? "1 month" : `${months} months`;
  const minutes = minutesOf(code) ?? 0;
  if (minutes % 60 === 0) return minutes === 60 ? "1 hour" : `${minutes / 60} hours`;
  return minutes === 1 ? "1 minute" : `${minutes} minutes`;
}

/** Nominal bar length in seconds; a month counts as 30 days (used only to compare and to extend a date). */
export function chartTimeframeSeconds(code: ChartTimeframe): number {
  if (code === "1d") return 86_400;
  if (code === "1w") return 7 * 86_400;
  const months = monthsOf(code);
  if (months !== null) return months * 30 * 86_400;
  return (minutesOf(code) ?? 1) * 60;
}

export function isIntradayTimeframe(code: string): boolean {
  return code !== "1d" && code !== "1w" && monthsOf(code) === null && code !== "D1" && code !== "W1" && code !== "MN1";
}

export type CustomUnit = "minutes" | "hours";

/** A custom timeframe from the form, or an error naming the allowed range. */
export function customTimeframe(amount: string, unit: CustomUnit): { code: ChartTimeframe } | { error: string } {
  const n = Number(amount);
  if (!/^\d+$/.test(amount.trim()) || !Number.isInteger(n)) return { error: "Enter a whole number." };
  if (unit === "hours") {
    if (n < 1 || n > MAX_HOURS) return { error: `Hours go from 1 to ${MAX_HOURS}.` };
    return { code: `${n * 60}m` };
  }
  if (n < 1 || n > MAX_MINUTES) return { error: `Minutes go from 1 to ${MAX_MINUTES}.` };
  return { code: `${n}m` };
}

/** Sorted shortest first, without repeats. */
export function sortTimeframes(codes: readonly ChartTimeframe[]): ChartTimeframe[] {
  return [...new Set(codes)].sort((a, b) => chartTimeframeSeconds(a) - chartTimeframeSeconds(b));
}

export function loadFavourites(storage: Pick<Storage, "getItem"> | null): ChartTimeframe[] {
  try {
    const raw = storage?.getItem(FAVOURITES_KEY);
    if (!raw) return DEFAULT_FAVOURITES;
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return DEFAULT_FAVOURITES;
    const valid = parsed.filter(isChartTimeframe);
    return valid.length > 0 ? sortTimeframes(valid) : DEFAULT_FAVOURITES;
  } catch {
    return DEFAULT_FAVOURITES;
  }
}

export function saveFavourites(storage: Pick<Storage, "setItem"> | null, codes: readonly ChartTimeframe[]): void {
  try {
    storage?.setItem(FAVOURITES_KEY, JSON.stringify(sortTimeframes(codes)));
  } catch {
    // Storage full or blocked: favourites stay for this visit only.
  }
}

/** Star or unstar. The last favourite cannot be removed, so the quick row is never empty. */
export function toggleFavourite(codes: readonly ChartTimeframe[], code: ChartTimeframe): ChartTimeframe[] {
  if (codes.includes(code)) return codes.length > 1 ? codes.filter((c) => c !== code) : [...codes];
  return sortTimeframes([...codes, code]);
}
