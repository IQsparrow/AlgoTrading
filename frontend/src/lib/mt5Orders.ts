import type { Mt5Connection, Mt5OrderRecord, Mt5Risk, Mt5Symbol } from "../api/mt5";
import { cmp, decimalsOf, fixed, isZero, minus, nonNegative, over, plus, times, whole, type Ratio } from "./decimalQ";

/**
 * The order ticket's arithmetic and its client-side checks (docs/29 section 12). Everything is exact
 * decimal maths on strings: no float touches a price, a volume or an amount of money. The checks here
 * only spare a round trip; the server's checks are the ones that count.
 */
export type OrderKind = "market" | "limit" | "stop";
export type Side = "buy" | "sell";
export type StopMode = "price" | "points";

export interface TicketInput {
  side: Side;
  kind: OrderKind;
  lots: string;
  /** The price of a limit or stop order. */
  price: string;
  slMode: StopMode;
  sl: string;
  tpMode: StopMode;
  tp: string;
}

export const EMPTY_TICKET: TicketInput = { side: "buy", kind: "market", lots: "", price: "", slMode: "price", sl: "", tpMode: "price", tp: "" };

export interface TicketContext {
  symbol: Mt5Symbol;
  bid: string | null;
  ask: string | null;
  risk: Mt5Risk | null;
  connection: Mt5Connection;
}

/** The profit currency has to be the account's for the margin estimate, and the calculation mode a plain one. */
const MARGIN_MODES = [0, 2, 3, 4];

const num = (text: string): Ratio | null => (text.trim() === "" ? null : nonNegative(text));

/** The smallest distance a stop may keep from its reference price: the broker's stops level, at least a point. */
export function minGap(symbol: Pick<Mt5Symbol, "stops_level" | "point">): Ratio | null {
  const point = nonNegative(symbol.point);
  if (!point) return null;
  const level = times(whole(symbol.stops_level), point);
  return cmp(level, point) > 0 ? level : point;
}

/** The price an order opens at: the ask for a buy and the bid for a sell, or the price typed for a limit or stop. */
export function entryPrice(input: TicketInput, bid: string | null, ask: string | null): string | null {
  if (input.kind === "market") return input.side === "buy" ? ask : bid;
  return num(input.price) ? input.price.trim() : null;
}

function atDigits(value: Ratio, digits: number): string {
  return fixed(value, digits);
}

/** A stop as a price. By distance it is the entry moved that many points to the loss or profit side. */
export function stopPrice(
  mode: StopMode, text: string, which: "sl" | "tp", side: Side, entry: string | null, symbol: Pick<Mt5Symbol, "point" | "digits">,
): string | null {
  const value = num(text);
  if (!value) return null;
  if (mode === "price") return text.trim();
  const base = entry === null ? null : nonNegative(entry);
  const point = nonNegative(symbol.point);
  if (!base || !point) return null;
  const move = times(value, point);
  const loss = which === "sl";
  const down = (side === "buy") === loss;
  return atDigits(down ? minus(base, move) : plus(base, move), symbol.digits);
}

/** The distance in points between two prices, always positive, to one decimal at most. */
export function pointsBetween(a: string, b: string, symbol: Pick<Mt5Symbol, "point">): string | null {
  const x = nonNegative(a);
  const y = nonNegative(b);
  const point = nonNegative(symbol.point);
  if (!x || !y || !point || isZero(point)) return null;
  const diff = cmp(x, y) >= 0 ? minus(x, y) : minus(y, x);
  return trim(fixed(over(diff, point), 1));
}

/** "12.0" -> "12", "12.5" -> "12.5". */
export function trim(text: string): string {
  return text.includes(".") ? text.replace(/0+$/, "").replace(/\.$/, "") : text;
}

/** What one lot of this size is worth per point of price movement, in the account currency. */
export function valuePerPoint(symbol: Pick<Mt5Symbol, "point" | "tick_size" | "tick_value">, lots: string): string | null {
  const n = num(lots);
  const point = nonNegative(symbol.point);
  const tickSize = nonNegative(symbol.tick_size);
  const tickValue = nonNegative(symbol.tick_value);
  if (!n || !point || !tickSize || !tickValue || isZero(tickSize)) return null;
  return trim(fixed(times(times(over(point, tickSize), tickValue), n), 4));
}

/** Money gained or lost when the price moves from `entry` to `target`, for these lots. */
export function moneyBetween(symbol: Pick<Mt5Symbol, "tick_size" | "tick_value">, lots: string, entry: string, target: string): string | null {
  const n = num(lots);
  const a = nonNegative(entry);
  const b = nonNegative(target);
  const tickSize = nonNegative(symbol.tick_size);
  const tickValue = nonNegative(symbol.tick_value);
  if (!n || !a || !b || !tickSize || !tickValue || isZero(tickSize)) return null;
  const diff = cmp(a, b) >= 0 ? minus(a, b) : minus(b, a);
  return fixed(times(times(over(diff, tickSize), tickValue), n), 2);
}

export interface Margin {
  amount: string | null;
  note: string;
}

/** An estimate: lots x contract size x price / leverage, in account currency. Only where that is exact enough. */
export function marginNeeded(symbol: Mt5Symbol, lots: string, entry: string | null, connection: Mt5Connection): Margin {
  const account = connection.account;
  const n = num(lots);
  const price = entry === null ? null : nonNegative(entry);
  const contract = nonNegative(symbol.contract_size);
  if (!account || !n || !price || !contract) return { amount: null, note: "Enter the lots to see the margin." };
  if (!MARGIN_MODES.includes(symbol.calc_mode) || symbol.currency_profit !== account.currency) {
    return { amount: null, note: `Not estimated here (${symbol.name} is priced in ${symbol.currency_profit || "another currency"}); the broker checks the margin.` };
  }
  const amount = over(times(times(n, contract), price), whole(account.leverage));
  return { amount: fixed(amount, 2), note: `Estimated at 1:${account.leverage}; the broker's own figure may differ.` };
}

export interface TicketNumbers {
  entry: string | null;
  slPrice: string | null;
  tpPrice: string | null;
  valuePerPoint: string | null;
  lossAtStop: string | null;
  profitAtTarget: string | null;
  margin: Margin;
}

export function ticketNumbers(input: TicketInput, ctx: TicketContext): TicketNumbers {
  const entry = entryPrice(input, ctx.bid, ctx.ask);
  const slPrice = stopPrice(input.slMode, input.sl, "sl", input.side, entry, ctx.symbol);
  const tpPrice = stopPrice(input.tpMode, input.tp, "tp", input.side, entry, ctx.symbol);
  return {
    entry,
    slPrice,
    tpPrice,
    valuePerPoint: valuePerPoint(ctx.symbol, input.lots),
    lossAtStop: entry !== null && slPrice !== null ? moneyBetween(ctx.symbol, input.lots, entry, slPrice) : null,
    profitAtTarget: entry !== null && tpPrice !== null ? moneyBetween(ctx.symbol, input.lots, entry, tpPrice) : null,
    margin: marginNeeded(ctx.symbol, input.lots, entry, ctx.connection),
  };
}

/** Whether lots fit the symbol's minimum, maximum and step. Exact: (lots - min) / step must be whole. */
export function lotsFit(symbol: Pick<Mt5Symbol, "volume_min" | "volume_max" | "volume_step">, lots: string): boolean {
  const n = num(lots);
  const min = nonNegative(symbol.volume_min);
  const max = nonNegative(symbol.volume_max);
  const step = nonNegative(symbol.volume_step);
  if (!n || !min || !max || !step || isZero(step) || isZero(n)) return false;
  if (cmp(n, min) < 0 || cmp(n, max) > 0) return false;
  const steps = over(minus(n, min), step);
  return steps.n % steps.d === 0n;
}

const sideText = (s: Side) => (s === "buy" ? "buy" : "sell");

/** The reasons the ticket cannot be sent, first one first. Empty when it can. */
export function ticketProblems(input: TicketInput, ctx: TicketContext): string[] {
  const out: string[] = [];
  const { symbol, connection, risk } = ctx;
  if (!connection.orders_allowed) out.push(connection.orders_note || "Orders are not allowed on this connection.");
  else if (connection.bridge_trading && !connection.bridge_trading.allowed) out.push("The bridge has trading switched off (its InpAllowTrading input).");
  if (!symbol.active) out.push(`${symbol.name} is not an active symbol.`);
  const lots = num(input.lots);
  if (!lots || isZero(lots)) out.push("Enter the lots.");
  else if (!lotsFit(symbol, input.lots)) {
    out.push(`Lots must be between ${trim(symbol.volume_min)} and ${trim(symbol.volume_max)} in steps of ${trim(symbol.volume_step)}.`);
  } else if (risk && cmp(lots, nonNegative(risk.max_lots_per_order) ?? lots) > 0) {
    out.push(`Over your limit of ${trim(risk.max_lots_per_order)} lots per order (risk settings).`);
  } else if (connection.bridge_trading && cmp(lots, nonNegative(connection.bridge_trading.max_lots_per_order) ?? lots) > 0) {
    out.push(`Over the bridge's own limit of ${trim(connection.bridge_trading.max_lots_per_order)} lots per order.`);
  }
  const bid = ctx.bid === null ? null : nonNegative(ctx.bid);
  const ask = ctx.ask === null ? null : nonNegative(ctx.ask);
  if (!bid || !ask) out.push("No live price yet. Watch this symbol and wait for a quote.");
  const gap = minGap(symbol);
  const entry = entryPrice(input, ctx.bid, ctx.ask);
  const entryQ = entry === null ? null : nonNegative(entry);
  if (input.kind !== "market") {
    if (!entryQ || isZero(entryQ)) out.push("Enter the order price.");
    else if (bid && ask && gap) {
      const buy = input.side === "buy";
      const good = input.kind === "limit" ? (buy ? cmp(entryQ, minus(ask, gap)) <= 0 : cmp(entryQ, plus(bid, gap)) >= 0) : (buy ? cmp(entryQ, plus(ask, gap)) >= 0 : cmp(entryQ, minus(bid, gap)) <= 0);
      if (!good) {
        const where = input.kind === "limit" ? (buy ? "below the ask" : "above the bid") : (buy ? "above the ask" : "below the bid");
        out.push(`A ${sideText(input.side)} ${input.kind} price must be ${where}, at least ${trim(fixed(gap, symbol.digits))} away.`);
      }
    }
  }
  const slPrice = stopPrice(input.slMode, input.sl, "sl", input.side, entry, symbol);
  const tpPrice = stopPrice(input.tpMode, input.tp, "tp", input.side, entry, symbol);
  if (input.sl.trim() !== "" && slPrice === null) out.push("The stop loss is not a number.");
  if (input.tp.trim() !== "" && tpPrice === null) out.push("The take profit is not a number.");
  if (risk?.require_stop && input.sl.trim() === "") out.push("A stop loss is required (risk settings).");
  const reference = input.kind === "market" ? (input.side === "buy" ? bid : ask) : entryQ;
  for (const [label, price, isStop] of [["stop loss", slPrice, true], ["take profit", tpPrice, false]] as const) {
    if (price === null) continue;
    const p = nonNegative(price);
    if (!p) continue;
    if (decimalsOf(price) > symbol.digits) {
      out.push(`${symbol.name} prices have ${symbol.digits} decimals; the ${label} has more.`);
      continue;
    }
    if (!reference || !gap) continue;
    const buy = input.side === "buy";
    const below = isStop === buy; // a buy's stop loss and a sell's take profit sit below the price
    const ok = below ? cmp(p, minus(reference, gap)) <= 0 : cmp(p, plus(reference, gap)) >= 0;
    if (!ok) out.push(`The ${label} must be ${below ? "below" : "above"} ${trim(fixed(reference, symbol.digits))}, at least ${trim(fixed(gap, symbol.digits))} away.`);
  }
  return out;
}

/** The body to send for a ticket: strings only, stops as prices. */
export function ticketRequest(input: TicketInput, ctx: TicketContext) {
  const numbers = ticketNumbers(input, ctx);
  return {
    action: input.kind,
    symbol: ctx.symbol.name,
    side: input.side,
    volume: trim(input.lots.trim()),
    ...(input.kind === "market" ? {} : { price: input.price.trim() }),
    ...(numbers.slPrice ? { sl: numbers.slPrice } : {}),
    ...(numbers.tpPrice ? { tp: numbers.tpPrice } : {}),
  } as const;
}

/** Close or partly close: whether `lots` fits the symbol and leaves nothing or a valid rest. */
export function closeProblem(symbol: Pick<Mt5Symbol, "volume_min" | "volume_step" | "volume_max">, held: string, lots: string): string {
  const n = num(lots);
  const all = nonNegative(held);
  const min = nonNegative(symbol.volume_min);
  const step = nonNegative(symbol.volume_step);
  if (!n || !all || !min || !step || isZero(n)) return "Enter the lots to close.";
  if (cmp(n, all) > 0) return `The position is only ${trim(held)} lots.`;
  if (cmp(n, min) < 0) return `The smallest size is ${trim(symbol.volume_min)} lots.`;
  const steps = over(minus(n, min), step);
  if (steps.n % steps.d !== 0n) return `Lots must be in steps of ${trim(symbol.volume_step)}.`;
  const rest = minus(all, n);
  if (!isZero(rest) && cmp(rest, min) < 0) return `What is left (${trim(fixed(rest, 8))}) would be below the smallest size ${trim(symbol.volume_min)}.`;
  return "";
}


/** Whether the connection takes changes now. With the kill switch on, closing and cancelling still work. */
export function canManage(c: Mt5Connection): boolean {
  if (c.orders_allowed) return true;
  return c.kill_switch === true && c.is_demo === true && c.state === "online" && c.orders_enabled !== false;
}

/** The action in words, with the side or ticket that makes it clear. */
export function actionText(o: Pick<Mt5OrderRecord, "action" | "side" | "position_ticket" | "order_ticket">): string {
  const side = o.side ? `${o.side.toUpperCase()} ` : "";
  switch (o.action) {
    case "market": return `${side}market`;
    case "limit": return `${side}limit`;
    case "stop": return `${side}stop`;
    case "modify_position": return `Change stops of position ${o.position_ticket}`;
    case "modify_order": return `Change pending order ${o.order_ticket}`;
    case "cancel_order": return `Cancel pending order ${o.order_ticket}`;
    default: return `Close position ${o.position_ticket}${o.side ? ` (${o.side})` : ""}`;
  }
}

/** What the broker or the app said about an order, in plain words. */
export function messageText(o: Mt5OrderRecord): string {
  if (o.status === "done") {
    const fill = o.result.price && o.result.volume ? `Filled ${trim(o.result.volume)} at ${o.result.price}` : "";
    return [o.result.message, fill].filter((s) => s !== "").join(". ");
  }
  if (o.result.message !== "") return `Broker: ${o.result.message}${o.result.retcode ? ` (${o.result.retcode})` : ""}`;
  return o.reason;
}
