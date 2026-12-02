import type { Mt5Sessions, Mt5Symbol } from "../api/mt5";

/** The most symbols one connection can watch (docs/29 section 10). */
export const MAX_WATCH = 30;
/** A quote older than this is shown as stale. */
export const STALE_MS = 10_000;
/** The watch panel and the account panel poll this often while they are on screen. */
export const QUOTE_POLL_MS = 1000;

interface Scaled {
  units: bigint;
  scale: number;
}

/** A plain decimal string as integer units and a scale. No float is involved. */
function scaled(value: string): Scaled | null {
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(value.trim());
  if (!match) return null;
  const fraction = match[3] ?? "";
  const units = BigInt(match[2] + fraction);
  return { units: match[1] === "-" ? -units : units, scale: fraction.length };
}

function at(value: Scaled, scale: number): bigint {
  return value.units * 10n ** BigInt(scale - value.scale);
}

function text(units: bigint, scale: number): string {
  const sign = units < 0n ? "-" : "";
  const digits = (units < 0n ? -units : units).toString().padStart(scale + 1, "0");
  return scale === 0 ? sign + digits : `${sign}${digits.slice(0, -scale)}.${digits.slice(-scale)}`;
}

/** (ask - bid) / point, rounded to a whole number of points; null when an input is not a decimal. */
export function spreadPoints(bid: string | null, ask: string | null, point: string): string | null {
  if (bid === null || ask === null) return null;
  const b = scaled(bid);
  const a = scaled(ask);
  const p = scaled(point);
  if (!b || !a || !p || p.units <= 0n) return null;
  const scale = Math.max(a.scale, b.scale, p.scale);
  const diff = at(a, scale) - at(b, scale);
  const step = at(p, scale);
  return ((diff * 2n + step) / (2n * step)).toString();
}

/** The mid price as an exact decimal string, (bid + ask) / 2. */
export function midText(bid: string, ask: string): string | null {
  const b = scaled(bid);
  const a = scaled(ask);
  if (!b || !a) return null;
  const scale = Math.max(a.scale, b.scale);
  return text((at(a, scale) + at(b, scale)) * 5n, scale + 1);
}

export type QuoteStatus = "none" | "stale" | "live";

/** A watched symbol with no price yet, a price older than 10 seconds, or a live price. */
export function quoteStatus(ageMs: number | null): QuoteStatus {
  if (ageMs === null) return "none";
  return ageMs > STALE_MS ? "stale" : "live";
}

export function ageText(ageMs: number | null): string {
  if (ageMs === null) return "--";
  if (ageMs < 1000) return `${Math.max(0, Math.round(ageMs))} ms`;
  const seconds = Math.round(ageMs / 1000);
  if (seconds < 120) return `${seconds} s`;
  return `${Math.round(seconds / 60)} min`;
}

/** Add or remove one symbol from a watch list; refuses to go past the limit. */
export function toggleWatch(current: string[], name: string): { next: string[]; error: string | null } {
  if (current.includes(name)) return { next: current.filter((n) => n !== name), error: null };
  if (current.length >= MAX_WATCH) {
    return { next: current, error: `The watch list is full (${MAX_WATCH} symbols). Remove one first.` };
  }
  return { next: [...current, name], error: null };
}

export interface GroupCount {
  group: string;
  count: number;
}

/** Groups come from the first part of each symbol's broker path. */
export function groupCounts(symbols: Pick<Mt5Symbol, "group">[]): GroupCount[] {
  const counts = new Map<string, number>();
  for (const s of symbols) counts.set(s.group, (counts.get(s.group) ?? 0) + 1);
  return [...counts.entries()].map(([group, count]) => ({ group, count })).sort((x, y) => x.group.localeCompare(y.group));
}

const DAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"] as const;
const IST_MINUTES = 330;

function minutes(clock: string): number {
  const [h, m] = clock.split(":").map(Number);
  return h * 60 + m;
}

function clock(total: number): string {
  const t = ((total % 1440) + 1440) % 1440;
  const text2 = (n: number) => String(n).padStart(2, "0");
  return total === 1440 ? "24:00" : `${text2(Math.floor(t / 60))}:${text2(t % 60)}`;
}

/**
 * Trading hours for the current IST day. The broker's sessions are UTC ranges per weekday; the IST day
 * runs from 18:30 UTC the day before to 18:30 UTC. Adjacent ranges are joined.
 */
export function hoursTodayIst(sessions: Mt5Sessions, now: Date = new Date()): string {
  const ist = new Date(now.getTime() + IST_MINUTES * 60_000);
  const today = ist.getUTCDay();
  const pieces: [number, number][] = [];
  const add = (dayIndex: number, offset: number) => {
    for (const [from, to] of sessions[DAYS[dayIndex]] ?? []) {
      const start = minutes(from) + offset;
      const end = minutes(to) + offset;
      const lo = Math.max(start, 0);
      const hi = Math.min(end, 1440);
      if (hi > lo) pieces.push([lo, hi]);
    }
  };
  add((today + 6) % 7, IST_MINUTES - 1440); // the UTC day before, after 18:30
  add(today, IST_MINUTES); // the UTC day, before 18:30
  if (pieces.length === 0) return "Closed today";
  pieces.sort((x, y) => x[0] - y[0]);
  const joined: [number, number][] = [];
  for (const [lo, hi] of pieces) {
    const last = joined[joined.length - 1];
    if (last && lo <= last[1]) last[1] = Math.max(last[1], hi);
    else joined.push([lo, hi]);
  }
  if (joined.length === 1 && joined[0][0] === 0 && joined[0][1] === 1440) return "All day";
  return joined.map(([lo, hi]) => `${clock(lo)}-${clock(hi)}`).join(", ");
}

const istClock = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Asia/Kolkata", day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
});
const utcClock = new Intl.DateTimeFormat("en-GB", {
  timeZone: "UTC", day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
});

/** A UTC instant as IST text, and the same instant in UTC for a hover title. */
export function istUtcText(ms: number): { ist: string; utc: string; iso: string } {
  const date = new Date(ms);
  if (Number.isNaN(date.getTime())) return { ist: "--", utc: "--", iso: "" };
  return { ist: `${istClock.format(date)} IST`, utc: `${utcClock.format(date)} UTC`, iso: date.toISOString() };
}

/** The same for an ISO string from the API. */
export function istUtcTextIso(iso: string): { ist: string; utc: string; iso: string } {
  return istUtcText(Date.parse(iso));
}

/** Contract size and lot sizes without trailing zeros: "100000", "0.01". */
export function plainNumber(value: string): string {
  const parts = scaled(value);
  if (!parts) return value;
  if (parts.scale === 0) return text(parts.units, 0);
  let units = parts.units;
  let scale = parts.scale;
  while (scale > 0 && units % 10n === 0n) {
    units /= 10n;
    scale -= 1;
  }
  return text(units, scale);
}

/** A broker's swap or profit as text with a sign colour tone. */
export function toneOf(value: string): "up" | "down" | "neutral" {
  const parts = scaled(value);
  if (!parts || parts.units === 0n) return "neutral";
  return parts.units > 0n ? "up" : "down";
}

/** Sum of decimal strings, exact; null when one is not a decimal. */
export function sumText(values: string[]): string | null {
  const parts = values.map(scaled);
  if (parts.some((p) => p === null)) return null;
  const valid = parts as Scaled[];
  const scale = Math.max(0, ...valid.map((p) => p.scale));
  return text(valid.reduce((sum, p) => sum + at(p, scale), 0n), scale);
}
