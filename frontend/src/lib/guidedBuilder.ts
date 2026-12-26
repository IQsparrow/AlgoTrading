import type { PremiumBreakout, RuleCondition, RuleGroup, RuleOperand, StrategyDsl, StrategyIndicator, Timeframe } from "../api/types";
import { applyPreset, legsOf, type LegPresetId } from "./legs";
import { DEFAULT_BREAKOUT, breakoutSummary, setBreakout } from "./premiumBreakout";
import { blankDsl } from "./strategyBuilder";
import { addOptionSelector, bumpVersion, setExitTime, setIn, setMarketSessions } from "./strategyForm";

/**
 * The guided builder: a few plain choices (what to trade, the idea, the times, the risk) become a
 * complete rule document. It only writes what the form can write, so the result opens in the form
 * for any further change; nothing here changes what the backend accepts.
 */

export type Market = "equity" | "futures" | "option" | "premium_breakout" | "spread" | "forex";
export type Idea = "ema_cross" | "rsi" | "macd" | "vwap" | "at_time";
export type Expiry = PremiumBreakout["expiry"];

export interface GuidedChoices {
  name: string;
  market: Market;
  idea: Idea;
  /** equity, futures and forex: buy on an up signal only, or also sell short on a down signal. */
  direction: "up" | "both";
  /** option: a call on an up signal, or a put on a down signal. */
  right: "CE" | "PE";
  expiry: Expiry;
  preset: LegPresetId;
  breakout: PremiumBreakout;
  timeframe: Timeframe;
  entryFrom: string;
  entryTo: string;
  exitAt: string;
  /** The entry time of the "at a fixed time" idea. */
  atTime: string;
  /** Forex centres; empty means all day. */
  sessions: string[];
  /** F&O starts on percent of capital: it is rounded down to whole lots, whatever the lot size is. */
  sizing: "fixed_qty" | "percent_capital";
  quantity: string;
  stop: string;
  target: "none" | "rr" | "percent";
  targetValue: string;
}

export const MARKETS: { id: Market; label: string; help: string; forex?: boolean }[] = [
  { id: "equity", label: "Stock or index", help: "Intraday on a stock or an index; rules read its own price." },
  { id: "futures", label: "Futures", help: "A futures contract, one month or the rolling series." },
  { id: "option", label: "Buy an option", help: "Rules read the index; a call is bought on an up signal or a put on a down signal." },
  { id: "premium_breakout", label: "Option premium breakout", help: "Buy the call or the put, whichever premium rises first after a set time. Backtest only." },
  { id: "spread", label: "Option spread", help: "Straddle, strangle, vertical or iron condor; all legs enter and exit together. Backtest only." },
  { id: "forex", label: "Forex pair", help: "A currency pair or gold on the Forex side; runs all day.", forex: true },
];

interface IdeaSpec {
  id: Idea;
  label: string;
  help: string;
  indicators: StrategyIndicator[];
  entry: RuleCondition[];
  exit: RuleCondition[];
  /** The same idea for a falling market: a short, or a put. */
  entryDown: RuleCondition[];
  exitDown: RuleCondition[];
  /** In words, for the summary line. */
  up: string;
  down: string;
  /** Not offered on the Forex side (needs Indian hours or traded volume). */
  indiaOnly?: boolean;
}

const cross = (left: string, direction: "above" | "below", right: RuleOperand): RuleCondition => ({ type: "crossover", left, right, direction });
const compare = (left: string, op: ">" | "<", value: string): RuleCondition => ({ type: "compare", left, op, right: { const: value } });

export const IDEAS: IdeaSpec[] = [
  {
    id: "ema_cross", label: "Trend: EMA 9 crosses EMA 21", help: "Enter when the fast average crosses the slow one; leave when it crosses back.",
    indicators: [{ id: "ema_9", type: "EMA", params: { period: 9 } }, { id: "ema_21", type: "EMA", params: { period: 21 } }],
    entry: [cross("ema_9", "above", "ema_21")], exit: [cross("ema_9", "below", "ema_21")],
    entryDown: [cross("ema_9", "below", "ema_21")], exitDown: [cross("ema_9", "above", "ema_21")],
    up: "EMA 9 crosses above EMA 21", down: "EMA 9 crosses below EMA 21",
  },
  {
    id: "rsi", label: "Momentum: RSI crosses 60", help: "Enter when RSI 14 crosses above 60; leave when it falls below 50.",
    indicators: [{ id: "rsi_14", type: "RSI", params: { period: 14 } }],
    entry: [cross("rsi_14", "above", { const: "60" })], exit: [compare("rsi_14", "<", "50")],
    entryDown: [cross("rsi_14", "below", { const: "40" })], exitDown: [compare("rsi_14", ">", "50")],
    up: "RSI 14 crosses above 60", down: "RSI 14 crosses below 40",
  },
  {
    id: "macd", label: "MACD crosses its signal line", help: "Enter when the MACD line crosses above its signal line; leave when it crosses back.",
    indicators: [{ id: "macd_12_26_9", type: "MACD", params: { fast: 12, slow: 26, signal: 9 } }],
    entry: [cross("macd_12_26_9.macd", "above", "macd_12_26_9.signal")], exit: [cross("macd_12_26_9.macd", "below", "macd_12_26_9.signal")],
    entryDown: [cross("macd_12_26_9.macd", "below", "macd_12_26_9.signal")], exitDown: [cross("macd_12_26_9.macd", "above", "macd_12_26_9.signal")],
    up: "MACD crosses above its signal line", down: "MACD crosses below its signal line",
  },
  {
    id: "vwap", label: "Price crosses VWAP", help: "Enter when the close crosses above the day's VWAP; leave when it crosses back. Needs traded volume: a stock or a future, not an index.", indiaOnly: true,
    indicators: [{ id: "vwap", type: "VWAP", params: {} }],
    entry: [cross("close", "above", "vwap")], exit: [cross("close", "below", "vwap")],
    entryDown: [cross("close", "below", "vwap")], exitDown: [cross("close", "above", "vwap")],
    up: "the close crosses above VWAP", down: "the close crosses below VWAP",
  },
  {
    id: "at_time", label: "At a fixed time each day", help: "No indicator: enter on the first bar at the time you set; leave at the stop, the target or the exit time.", indiaOnly: true,
    indicators: [],
    entry: [compare("close", ">", "0")], exit: [compare("close", "<", "0")],
    entryDown: [compare("close", ">", "0")], exitDown: [compare("close", "<", "0")],
    up: "the time is reached", down: "the time is reached",
  },
];

const ideaOf = (id: Idea): IdeaSpec => IDEAS.find((i) => i.id === id) ?? IDEAS[0];

/** The ideas a market can use. A premium breakout has none: the premium is the idea. */
export function ideasFor(market: Market): IdeaSpec[] {
  if (market === "premium_breakout") return [];
  // Option rules read the index, which has no traded volume, so it has no VWAP.
  const onIndex = market === "option" || market === "spread";
  return IDEAS.filter((i) => !(market === "forex" && i.indiaOnly) && !(onIndex && i.id === "vwap"));
}

const BASE: Omit<GuidedChoices, "market" | "name"> = {
  idea: "ema_cross", direction: "up", right: "CE", expiry: "CURRENT_WEEK", preset: "straddle", breakout: DEFAULT_BREAKOUT,
  timeframe: "15m", entryFrom: "09:15", entryTo: "15:00", exitAt: "15:15", atTime: "09:20", sessions: [],
  sizing: "fixed_qty", quantity: "1", stop: "1", target: "rr", targetValue: "2",
};

const PER_MARKET: Record<Market, Partial<GuidedChoices>> = {
  equity: {},
  futures: { sizing: "percent_capital", quantity: "50", stop: "0.5" },
  option: { timeframe: "5m", sizing: "percent_capital", quantity: "25", stop: "30", target: "percent", targetValue: "60" },
  premium_breakout: { timeframe: "5m", entryTo: "14:30", sizing: "percent_capital", quantity: "25", stop: "30", target: "percent", targetValue: "60" },
  spread: { idea: "at_time", timeframe: "5m", sizing: "percent_capital", quantity: "50", stop: "50", target: "percent", targetValue: "50" },
  forex: { direction: "both", sessions: ["london", "new_york"], quantity: "0.1", stop: "0.3" },
};

/** Sensible starting values for a market. Picking another market starts from its own values and keeps the name. */
export function defaultsFor(market: Market, name = ""): GuidedChoices {
  return { ...BASE, ...PER_MARKET[market], breakout: { ...DEFAULT_BREAKOUT, rise: { ...DEFAULT_BREAKOUT.rise } }, market, name };
}

const HHMM = /^([01]\d|2[0-3]):[0-5]\d$/;
const POSITIVE = /^\d{1,9}(\.\d{1,6})?$/;
const positive = (text: string) => POSITIVE.test(text) && Number(text) > 0;
const TF_MINUTES: Record<string, number> = { "1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30, "60m": 60 };

function addMinutes(hhmm: string, minutes: number): string {
  const total = Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3)) + minutes;
  return `${String(Math.floor(total / 60) % 24).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
}

export const usesTimes = (c: GuidedChoices): boolean => c.market !== "forex";
export const usesAtTime = (c: GuidedChoices): boolean => c.market !== "premium_breakout" && c.market !== "forex" && c.idea === "at_time";
/** Short rules are offered where a short is allowed and the idea has a direction. */
export const offersBoth = (c: GuidedChoices): boolean => ["equity", "futures", "forex"].includes(c.market) && c.idea !== "at_time";

/** What stops the build, in words for the person. Empty when the choices can be built. */
export function guidedProblems(c: GuidedChoices): string[] {
  const out: string[] = [];
  if (c.timeframe === "1d" && c.market !== "futures") out.push("Daily bars are for futures only; pick an intraday timeframe.");
  if (usesTimes(c)) {
    if (usesAtTime(c)) {
      if (!HHMM.test(c.atTime)) out.push("Enter time must be HH:MM, for example 09:20.");
    } else if ((c.entryFrom !== "" || c.entryTo !== "") && !(HHMM.test(c.entryFrom) && HHMM.test(c.entryTo) && c.entryFrom < c.entryTo)) {
      out.push("Entry times must be HH:MM with the start before the end, or both empty for all day.");
    }
    if (c.exitAt !== "" && !HHMM.test(c.exitAt)) out.push("Exit time must be HH:MM, or empty to hold.");
  }
  if (c.market === "premium_breakout") {
    if (!HHMM.test(c.breakout.reference_time)) out.push("Reference time must be HH:MM, for example 09:45.");
    if (!positive(c.breakout.rise.value)) out.push("The rise must be a number above 0.");
  }
  if (!positive(c.quantity)) out.push("Trade size must be a number above 0.");
  else if (c.sizing === "percent_capital" && Number(c.quantity) > 100) out.push("Percent of capital can be 100 at most.");
  if (!positive(c.stop)) out.push("Stop must be a number above 0.");
  if (c.target !== "none" && !positive(c.targetValue)) out.push("Target must be a number above 0, or choose no target.");
  return out;
}

const group = (op: "AND" | "OR", conditions: RuleCondition[]): RuleGroup => ({ type: "group", op, conditions: conditions.map((c) => ({ ...c })) });

/** The rule document for a set of choices. The form can open and change every part of it. */
export function buildGuided(c: GuidedChoices): StrategyDsl {
  const forex = c.market === "forex";
  let dsl = blankDsl(c.name.trim() || "New strategy", forex);
  dsl.context.timeframe = c.timeframe;
  if (c.market !== "premium_breakout") {
    const idea = ideaOf(c.idea);
    // A put is bought on the down signal: the same idea for a falling market.
    const down = c.market === "option" && c.right === "PE";
    dsl.indicators = idea.indicators.map((i) => ({ ...i, params: { ...i.params } }));
    dsl.entry = group("AND", down ? idea.entryDown : idea.entry);
    dsl.exit = group("OR", down ? idea.exitDown : idea.exit);
    if (offersBoth(c) && c.direction === "both") {
      dsl = bumpVersion(dsl, "1.1");
      dsl.short_entry = group("AND", idea.entryDown);
      dsl.short_exit = group("OR", idea.exitDown);
    }
  }
  if (!forex) {
    if (usesAtTime(c)) {
      dsl.context.session_filter = { start: c.atTime, end: addMinutes(c.atTime, TF_MINUTES[c.timeframe] ?? 15) };
    } else {
      dsl.context.session_filter = c.entryFrom === "" && c.entryTo === "" ? null : { start: c.entryFrom, end: c.entryTo };
    }
    dsl = setExitTime(dsl, c.exitAt);
  } else {
    dsl = setMarketSessions(dsl, c.sessions);
  }
  if (c.market === "option") dsl = setIn(addOptionSelector(dsl, c.right), ["option", "expiry"], c.expiry);
  if (c.market === "spread") {
    dsl = applyPreset(dsl, c.preset);
    dsl = setIn(dsl, ["options"], (legsOf(dsl) ?? []).map((leg) => ({ ...leg, expiry: c.expiry })));
  }
  if (c.market === "premium_breakout") dsl = setBreakout(dsl, true, c.breakout);
  dsl.risk.position_sizing = { method: c.sizing, value: c.quantity };
  dsl.risk.stop_loss = { method: "percent", value: c.stop };
  if (c.target === "none") delete dsl.risk.target;
  else dsl.risk.target = { method: c.market === "spread" ? "percent" : c.target, value: c.targetValue };
  return dsl;
}

/** The choices as one or two sentences, so the person can check them before building. */
export function guidedSummary(c: GuidedChoices): string {
  const parts: string[] = [];
  if (c.market === "premium_breakout") {
    parts.push(`${breakoutSummary(c.breakout)}.`);
  } else {
    const idea = ideaOf(c.idea);
    const timed = idea.id === "at_time";
    const when = timed ? `at ${c.atTime}` : `when ${c.market === "option" && c.right === "PE" ? idea.down : idea.up}`;
    const what = c.market === "option" ? `Buy the ATM ${c.right === "CE" ? "call" : "put"}`
      : c.market === "spread" ? `Open the ${c.preset.replace("_", " ")}` : "Buy";
    const short = offersBoth(c) && c.direction === "both" ? `; sell short when ${idea.down}` : "";
    parts.push(`${what} ${when}${short}, on ${c.timeframe} bars.`);
  }
  if (c.market === "forex") {
    parts.push(c.sessions.length > 0 ? `Entries only in the ${c.sessions.map((s) => s.replace("_", " ")).join(" and ")} session.` : "Entries all day.");
  } else {
    if (!usesAtTime(c) && c.entryFrom !== "") parts.push(`Entries from ${c.entryFrom} to ${c.entryTo} IST.`);
    parts.push(c.exitAt !== "" ? `Everything is closed at ${c.exitAt} IST.` : "No exit time: a position is held until its stop, target or exit rule.");
  }
  const premium = ["option", "premium_breakout", "spread"].includes(c.market);
  const target = c.target === "none" ? "no target" : c.target === "rr" && c.market !== "spread" ? `target ${c.targetValue} × the stop` : `target ${c.targetValue} %`;
  const size = c.sizing === "percent_capital" ? `${c.quantity} % of the capital` : `${c.quantity} ${c.market === "forex" ? "lots" : "units"}`;
  parts.push(`Stop ${c.stop} %${premium ? " of the premium" : ""}, ${target}, ${size} per trade.`);
  return parts.join(" ");
}
