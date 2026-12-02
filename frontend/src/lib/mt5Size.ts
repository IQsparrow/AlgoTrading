import type { Mt5Symbol } from "../api/mt5";

/** An exact fraction. Every figure here is a ratio of whole numbers, so there is no float anywhere. */
interface Ratio {
  n: bigint;
  d: bigint;
}

function ratio(value: string): Ratio | null {
  const match = /^(\d+)(?:\.(\d+))?$/.exec(value.trim());
  if (!match) return null;
  const fraction = match[2] ?? "";
  return { n: BigInt(match[1] + fraction), d: 10n ** BigInt(fraction.length) };
}

const times = (a: Ratio, b: Ratio): Ratio => ({ n: a.n * b.n, d: a.d * b.d });
const over = (a: Ratio, b: Ratio): Ratio => ({ n: a.n * b.d, d: a.d * b.n });
const isZero = (a: Ratio): boolean => a.n === 0n;

/** The value rounded half up to a fixed number of decimals. */
function fixed(value: Ratio, decimals: number): string {
  const scale = 10n ** BigInt(decimals);
  const units = (value.n * scale * 2n + value.d) / (value.d * 2n);
  const digits = units.toString().padStart(decimals + 1, "0");
  return decimals === 0 ? digits : `${digits.slice(0, -decimals)}.${digits.slice(-decimals)}`;
}

export interface SizeInput {
  equity: string;
  riskPercent: string;
  stopPoints: string;
}

export interface SizeResult {
  lots: string;
  lossAtStop: string;
  lossPerLot: string;
  tooSmall: boolean;
  cappedAtMax: boolean;
}

/** What is wrong with the form, by field. Empty when it can be calculated. */
export function sizeFormProblems(input: SizeInput): Record<string, string> {
  const found: Record<string, string> = {};
  const equity = ratio(input.equity);
  const risk = ratio(input.riskPercent);
  const stop = ratio(input.stopPoints);
  if (!equity || isZero(equity)) found.equity = "Enter the account equity, a number above 0.";
  if (!risk || isZero(risk) || risk.n > 100n * risk.d) found.riskPercent = "Risk must be above 0 and at most 100.";
  if (!stop || isZero(stop)) found.stopPoints = "Enter the stop distance in points, a number above 0.";
  return found;
}

/**
 * Lots from the broker's own settings: a tick is worth tick_value per lot in the account currency,
 * the stop is a number of points, and the size is rounded down to the volume step so the loss at the
 * stop never exceeds the risk asked for. Null when an input or a symbol setting is not a usable number.
 */
export function brokerPositionSize(
  symbol: Pick<Mt5Symbol, "point" | "tick_size" | "tick_value" | "volume_min" | "volume_max" | "volume_step">,
  input: SizeInput,
): SizeResult | null {
  const equity = ratio(input.equity);
  const risk = ratio(input.riskPercent);
  const stop = ratio(input.stopPoints);
  const point = ratio(symbol.point);
  const tickSize = ratio(symbol.tick_size);
  const tickValue = ratio(symbol.tick_value);
  const min = ratio(symbol.volume_min);
  const max = ratio(symbol.volume_max);
  const step = ratio(symbol.volume_step);
  if (!equity || !risk || !stop || !point || !tickSize || !tickValue || !min || !max || !step) return null;
  if (isZero(stop) || isZero(tickSize) || isZero(tickValue) || isZero(step)) return null;

  const riskAmount = over(times(equity, risk), { n: 100n, d: 1n });
  const lossPerLot = times(over(times(stop, point), tickSize), tickValue);
  if (isZero(lossPerLot)) return null;
  const raw = over(riskAmount, lossPerLot);
  const steps = (raw.n * step.d) / (raw.d * step.n);
  let lots: Ratio = times({ n: steps, d: 1n }, step);
  const capped = lots.n * max.d > max.n * lots.d;
  if (capped) lots = max;
  const tooSmall = lots.n * min.d < min.n * lots.d;
  if (tooSmall) lots = { n: 0n, d: 1n };
  const decimals = Math.max(2, (symbol.volume_step.split(".")[1] ?? "").replace(/0+$/, "").length);
  return {
    lots: fixed(lots, decimals),
    lossAtStop: fixed(times(lots, lossPerLot), 2),
    lossPerLot: fixed(lossPerLot, 2),
    tooSmall,
    cappedAtMax: capped && !tooSmall,
  };
}

/** What `points` points cost per lot, in the account currency (tick value per lot per tick). */
export function costOfPoints(symbol: Pick<Mt5Symbol, "point" | "tick_size" | "tick_value">, points: string, lots = "1"): string | null {
  const p = ratio(points);
  const point = ratio(symbol.point);
  const tickSize = ratio(symbol.tick_size);
  const tickValue = ratio(symbol.tick_value);
  const n = ratio(lots);
  if (!p || !point || !tickSize || !tickValue || !n || isZero(tickSize)) return null;
  return fixed(times(times(over(times(p, point), tickSize), tickValue), n), 2);
}

/** One night's swap per lot, with its unit, for the swap modes whose unit is clear. */
export function swapDescription(symbol: Pick<Mt5Symbol, "swap_mode" | "swap_long" | "swap_short" | "currency_base" | "currency_margin">): string {
  // ENUM_SYMBOL_SWAP_MODE; the reopen modes (7, 8) are not described.
  const unit: Record<number, string> = {
    0: "disabled",
    1: "points",
    2: `${symbol.currency_base} (the symbol's base currency)`,
    3: `${symbol.currency_margin} (the margin currency)`,
    4: "the account currency",
    5: "percent per year, on the current price",
    6: "percent per year, on the open price",
  };
  const label = unit[symbol.swap_mode];
  if (label === undefined) return `Swap mode ${symbol.swap_mode} is not described here; long ${symbol.swap_long}, short ${symbol.swap_short}.`;
  if (symbol.swap_mode === 0) return "This symbol has no swap.";
  return `Per lot per night, in ${label}: long ${symbol.swap_long}, short ${symbol.swap_short}. A negative value is a charge.`;
}
