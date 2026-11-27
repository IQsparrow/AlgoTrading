import type { Holiday, MarketStatus } from "../api/market";

export type MarketTone = "green" | "grey";

export interface MarketText {
  text: string;
  tone: MarketTone;
  /** Set when the holiday calendar was never entered. */
  warning: string | null;
}

export const CALENDAR_WARNING = "Holiday calendar not entered: weekdays are treated as trading days.";

const TIME = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Asia/Kolkata",
  weekday: "short",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

/** { day: "Mon", time: "09:15" } for an instant, in IST. */
function istParts(iso: string): { day: string; time: string } | null {
  const ms = Date.parse(iso);
  if (Number.isNaN(ms)) {
    return null;
  }
  const parts = TIME.formatToParts(new Date(ms));
  const pick = (type: string) => parts.find((p) => p.type === type)?.value ?? "";
  return { day: pick("weekday"), time: `${pick("hour")}:${pick("minute")}` };
}

/** The top bar line for the exchange: open, closed, holiday, or unknown. */
export function marketText(status: MarketStatus | null, failed: boolean): MarketText {
  if (status === null) {
    return {
      text: failed ? "Market status unavailable" : "Checking market...",
      tone: "grey",
      warning: null,
    };
  }
  const warning = status.holidays_loaded ? null : CALENDAR_WARNING;
  const name = status.exchange;
  if (status.holiday !== null) {
    return { text: `${name} holiday: ${status.holiday}`, tone: "grey", warning };
  }
  if (status.open) {
    const closes = status.closes_at === null ? null : istParts(status.closes_at);
    const time = closes?.time ?? status.session_close;
    return { text: `${name} open · closes ${time}`, tone: "green", warning };
  }
  const opens = status.next_open_at === null ? null : istParts(status.next_open_at);
  const text = opens === null ? `${name} closed` : `${name} closed · opens ${opens.day} ${opens.time}`;
  return { text, tone: "grey", warning };
}

/** PAPER, or LIVE PAPER while a paper-live deployment is enabled (from the same status route). */
export function modeBadgeFor(livePaperActive: boolean | null): {
  variant: "paper" | "live-paper";
  text: string;
} {
  return livePaperActive === true
    ? { variant: "live-paper", text: "LIVE PAPER" }
    : { variant: "paper", text: "PAPER" };
}

const DAY = /^(\d{4})-(\d{2})-(\d{2})$/;

/** A real calendar date in YYYY-MM-DD form. */
export function isIsoDay(value: string): boolean {
  const match = DAY.exec(value);
  if (match === null) {
    return false;
  }
  const [year, month, day] = [Number(match[1]), Number(match[2]), Number(match[3])];
  const date = new Date(Date.UTC(year, month - 1, day));
  return date.getUTCFullYear() === year && date.getUTCMonth() === month - 1 && date.getUTCDate() === day;
}

export interface ParsedHolidays {
  rows: Holiday[];
  errors: string[];
}

/** Lines of "YYYY-MM-DD name"; the name is optional. Blank lines are skipped. */
export function parseHolidayLines(text: string): ParsedHolidays {
  const rows: Holiday[] = [];
  const errors: string[] = [];
  text.split(/\r?\n/).forEach((raw, index) => {
    const line = raw.trim();
    if (line === "") {
      return;
    }
    const [day, ...rest] = line.split(/\s+/);
    if (!isIsoDay(day)) {
      errors.push(`Line ${index + 1}: "${day}" is not a date like 2026-01-26.`);
      return;
    }
    rows.push({ day, name: rest.join(" ") });
  });
  return { rows, errors };
}

export function sortHolidays(list: Holiday[]): Holiday[] {
  return [...list].sort((a, b) => a.day.localeCompare(b.day));
}

export function removeHoliday(list: Holiday[], index: number): Holiday[] {
  return list.filter((_, i) => i !== index);
}

export function sameHolidays(a: Holiday[], b: Holiday[]): boolean {
  return a.length === b.length && a.every((h, i) => h.day === b[i].day && h.name === b[i].name);
}

/** The whole list; a blank name is left out. */
export function holidayBody(list: Holiday[]): { holidays: { day: string; name?: string }[] } {
  return {
    holidays: list.map((h) => (h.name.trim() === "" ? { day: h.day } : { day: h.day, name: h.name.trim() })),
  };
}

const WEEKDAY = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", weekday: "short" });

export function weekdayOf(day: string): string {
  return isIsoDay(day) ? WEEKDAY.format(new Date(`${day}T00:00:00Z`)) : "";
}
