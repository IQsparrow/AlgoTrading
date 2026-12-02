/**
 * Exact decimal arithmetic for prices, volumes and money. A value is a fraction of two BigInts, so no
 * float is involved anywhere and a result is never off by a rounding error.
 */
export interface Ratio {
  n: bigint;
  d: bigint; // always above zero
}

/** A signed decimal string such as "-1.2300"; null for anything else. */
export function parse(value: string): Ratio | null {
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(value.trim());
  if (!match) return null;
  const fraction = match[3] ?? "";
  const n = BigInt(match[2] + fraction);
  return { n: match[1] === "-" ? -n : n, d: 10n ** BigInt(fraction.length) };
}

/** An unsigned decimal string; null for anything else, a minus sign included. */
export function nonNegative(value: string): Ratio | null {
  return /^\d/.test(value.trim()) ? parse(value) : null;
}

export const whole = (n: number | bigint): Ratio => ({ n: BigInt(n), d: 1n });
export const times = (a: Ratio, b: Ratio): Ratio => ({ n: a.n * b.n, d: a.d * b.d });
export const over = (a: Ratio, b: Ratio): Ratio => (b.n < 0n ? { n: -a.n * b.d, d: a.d * -b.n } : { n: a.n * b.d, d: a.d * b.n });
export const plus = (a: Ratio, b: Ratio): Ratio => ({ n: a.n * b.d + b.n * a.d, d: a.d * b.d });
export const minus = (a: Ratio, b: Ratio): Ratio => ({ n: a.n * b.d - b.n * a.d, d: a.d * b.d });
export const isZero = (a: Ratio): boolean => a.n === 0n;
export const abs = (a: Ratio): Ratio => ({ n: a.n < 0n ? -a.n : a.n, d: a.d });

/** -1, 0 or 1. */
export function cmp(a: Ratio, b: Ratio): number {
  const left = a.n * b.d;
  const right = b.n * a.d;
  return left < right ? -1 : left > right ? 1 : 0;
}

/** The value rounded half away from zero to a fixed number of decimals, as text. */
export function fixed(value: Ratio, decimals: number): string {
  const scale = 10n ** BigInt(decimals);
  const negative = value.n < 0n;
  const magnitude = negative ? -value.n : value.n;
  const units = (magnitude * scale * 2n + value.d) / (value.d * 2n);
  const digits = units.toString().padStart(decimals + 1, "0");
  const text = decimals === 0 ? digits : `${digits.slice(0, -decimals)}.${digits.slice(-decimals)}`;
  return negative && units !== 0n ? `-${text}` : text;
}

/** How many decimals a plain decimal string has (trailing zeros not counted). */
export function decimalsOf(value: string): number {
  const fraction = value.split(".")[1] ?? "";
  return fraction.replace(/0+$/, "").length;
}
