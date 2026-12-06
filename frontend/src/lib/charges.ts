import type { RateValues } from "../api/rates";

export type ChargeSegment = "equity" | "fut" | "opt";
export type ChargeSide = "BUY" | "SELL";

export interface ChargeLeg {
  side: ChargeSide;
  turnover: number;
  brokerage: number;
  stt: number;
  exchange: number;
  sebi: number;
  stamp: number;
  gst: number;
  total: number;
}

interface LegRates {
  brokerageRate: number | null;
  brokerageFlat: number | null;
  brokerageCap: number;
  stt: number;
  exchange: number;
  sebi: number;
  stamp: number;
  gst: number;
}

export const SEGMENT_LABELS: Record<ChargeSegment, string> = {
  equity: "Equity intraday",
  fut: "Index/stock futures",
  opt: "Index/stock options (premium)",
};

const round2 = (value: number) => Math.round((value + Number.EPSILON) * 100) / 100;

function num(raw: unknown, name: string): number {
  const value = typeof raw === "string" ? Number(raw) : NaN;
  if (!Number.isFinite(value)) throw new Error(`The rate set in force has no "${name}" value.`);
  return value;
}

/** The rates one segment uses, read from the values in force (the same keys and formulas as the backend cost models, backend/app/fno/costs.py and backtest/costs.py). */
export function legRates(values: RateValues, segment: ChargeSegment): LegRates {
  if (segment === "equity") {
    const t = (values.equity_intraday ?? {}) as Record<string, string>;
    return {
      brokerageRate: num(t.brokerage_rate, "equity_intraday.brokerage_rate"), brokerageFlat: null, brokerageCap: num(t.brokerage_cap, "equity_intraday.brokerage_cap"),
      stt: num(t.stt_sell_rate, "equity_intraday.stt_sell_rate"), exchange: num(t.exchange_rate, "equity_intraday.exchange_rate"),
      sebi: num(t.sebi_rate, "equity_intraday.sebi_rate"), stamp: num(t.stamp_buy_rate, "equity_intraday.stamp_buy_rate"), gst: num(t.gst_rate, "equity_intraday.gst_rate"),
    };
  }
  const fut = segment === "fut";
  const key = (name: string) => num(values[name], name);
  return {
    brokerageRate: null, brokerageFlat: key("brokerage_flat_inr"), brokerageCap: key("brokerage_cap_inr"),
    stt: key(fut ? "stt_fut_sell" : "stt_opt_sell_premium"), exchange: key(fut ? "exchange_fut" : "exchange_opt"),
    sebi: key("sebi"), stamp: key(fut ? "stamp_buy_fut" : "stamp_buy_opt"), gst: key("gst"),
  };
}

/** Charges for one order leg. Turnover is price x quantity (the premium for options). */
export function chargeLeg(rates: LegRates, side: ChargeSide, turnover: number): ChargeLeg {
  const base = rates.brokerageRate === null ? rates.brokerageFlat ?? 0 : turnover * rates.brokerageRate;
  const brokerage = round2(Math.min(base, rates.brokerageCap));
  const stt = side === "SELL" ? round2(turnover * rates.stt) : 0;
  const exchange = round2(turnover * rates.exchange);
  const sebi = round2(turnover * rates.sebi);
  const stamp = side === "BUY" ? round2(turnover * rates.stamp) : 0;
  const gst = round2((brokerage + exchange + sebi) * rates.gst);
  return { side, turnover, brokerage, stt, exchange, sebi, stamp, gst, total: round2(brokerage + stt + exchange + sebi + stamp + gst) };
}

export interface ChargesResult {
  buy: ChargeLeg;
  sell: ChargeLeg;
  roundTrip: number;
}

/** Both legs of a round trip. Exit-by-exercise STT is not modelled. */
export function roundTripCharges(values: RateValues, segment: ChargeSegment, buyTurnover: number, sellTurnover: number): ChargesResult {
  const rates = legRates(values, segment);
  const buy = chargeLeg(rates, "BUY", buyTurnover);
  const sell = chargeLeg(rates, "SELL", sellTurnover);
  return { buy, sell, roundTrip: round2(buy.total + sell.total) };
}