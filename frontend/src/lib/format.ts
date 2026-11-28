export type ValueTone = "up" | "down" | "neutral";

interface DecimalParts {
  negative: boolean;
  digits: string;
  scale: number;
}

function parseDecimal(value: string): DecimalParts | null {
  const match = /^([+-]?)(\d+)(?:\.(\d*))?(?:[eE]([+-]?\d+))?$/.exec(value.trim());
  if (!match || value.length > 1000) return null;
  const exponent = Number(match[4] ?? "0");
  if (!Number.isInteger(exponent) || Math.abs(exponent) > 1000) return null;
  return {
    negative: match[1] === "-",
    digits: (match[2] + (match[3] ?? "")).replace(/^0+(?=\d)/, ""),
    scale: (match[3]?.length ?? 0) - exponent,
  };
}

function rounded(value: string, places: number, shift = 0): { amount: string; tone: ValueTone } | null {
  const parts = parseDecimal(value);
  if (!parts || !Number.isInteger(places) || places < 0 || places > 20) return null;
  const cut = parts.scale - shift - places;
  let units: bigint;
  if (cut <= 0) {
    units = BigInt(parts.digits + "0".repeat(-cut));
  } else {
    const padded = parts.digits.padStart(cut + 1, "0");
    units = BigInt(padded.slice(0, -cut));
    if (padded[padded.length - cut] >= "5") units += 1n;
  }
  const digits = units.toString().padStart(places + 1, "0");
  const whole = places ? digits.slice(0, -places) : digits;
  const fraction = places ? `.${digits.slice(-places)}` : "";
  const amount = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + fraction;
  return { amount, tone: units === 0n ? "neutral" : parts.negative ? "down" : "up" };
}

export function formatMoney(value: string, places = 2): string {
  const result = rounded(value, places);
  return result ? (result.tone === "down" ? "−" : "") + result.amount : "--";
}

export function formatDelta(value: string, places = 2): { text: string; arrow: string; tone: ValueTone } {
  const result = rounded(value, places);
  if (!result) return { text: "--", arrow: "", tone: "neutral" };
  const sign = result.tone === "up" ? "+" : result.tone === "down" ? "−" : "";
  return {
    text: sign + result.amount,
    arrow: result.tone === "up" ? "▲" : result.tone === "down" ? "▼" : "",
    tone: result.tone,
  };
}

export function formatPercent(fraction: string, places = 2): string {
  const result = rounded(fraction, places, 2);
  return result ? (result.tone === "down" ? "−" : "") + result.amount + "%" : "--";
}

export function sumDecimalStrings(values: string[]): string | null {
  const parts = values.map(parseDecimal);
  if (parts.some((part) => part === null)) return null;
  const valid = parts.filter((part): part is DecimalParts => part !== null);
  const scale = Math.max(0, ...valid.map((part) => part.scale));
  const total = valid.reduce((sum, part) => {
    const units = BigInt(part.digits + "0".repeat(scale - part.scale));
    return sum + (part.negative ? -units : units);
  }, 0n);
  const digits = (total < 0n ? -total : total).toString().padStart(scale + 1, "0");
  return (total < 0n ? "-" : "") + (scale ? `${digits.slice(0, -scale)}.${digits.slice(-scale)}` : digits);
}

/** -1, 0 or 1 comparing two decimal strings exactly; null when either is not a decimal. */
export function compareDecimals(a: string, b: string): -1 | 0 | 1 | null {
  const x = parseDecimal(a);
  const y = parseDecimal(b);
  if (x === null || y === null) return null;
  const scale = Math.max(x.scale, y.scale, 0);
  const units = (part: DecimalParts) => {
    const n = BigInt(part.digits + "0".repeat(scale - part.scale));
    return part.negative ? -n : n;
  };
  const left = units(x);
  const right = units(y);
  return left < right ? -1 : left > right ? 1 : 0;
}

function formatInstant(value: string, options: Intl.DateTimeFormatOptions): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "--" : new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Kolkata", ...options,
  }).format(date);
}

export function formatIstTime(value: string): string {
  return formatInstant(value, { hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });
}

export function formatIstDate(value: string): string {
  return formatInstant(value, { day: "2-digit", month: "short", year: "numeric" });
}

/** An engine exit reason as a sentence ("trailing stop hit" -> "Trailing stop hit"); empty is "--". */
export function exitReasonLabel(reason: string | null | undefined): string {
  const text = (reason ?? "").trim();
  return text === "" ? "--" : text.charAt(0).toUpperCase() + text.slice(1);
}

/** A backend enum as words ("TOKEN_EXPIRED" -> "Token expired", "ENTER_LONG" -> "Enter long"). */
export function enumLabel(value: string | null | undefined): string {
  const text = (value ?? "").trim().replace(/[_-]+/g, " ").toLowerCase();
  return text === "" ? "--" : text.charAt(0).toUpperCase() + text.slice(1);
}
