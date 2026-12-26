import type { Mt5BotMode, Mt5BotSignal, Mt5BotStatus, Mt5Decision, Mt5DecisionOutcome, Mt5DeploymentBody, Mt5OrderRecord, Mt5SignalSource } from "../api/mt5";
import type { Bar } from "./candles";
import { SIGNAL_DOWN, SIGNAL_UP, type SignalMarker } from "./signals";
import { cmp, fixed, nonNegative, parse, whole } from "./decimalQ";

/** Screens for strategy bots read these (docs/29 section 13). Amounts stay strings; nothing here uses a float for money. */

export const STATUS_TEXT: Record<Mt5BotStatus, string> = {
  stopped: "Stopped",
  starting: "Starting: loading history",
  running: "Running",
  paused: "Paused",
  error: "Error",
};

export const MODE_TEXT: Record<Mt5BotMode, string> = {
  approval: "Approval: you confirm each order",
  auto: "Auto: orders are sent at once",
};

export const SOURCE_TEXT: Record<Mt5SignalSource, string> = {
  rules: "The strategy's entry rules",
  external: "Outside signals (Telegram)",
};

export const SOURCE_HINT =
  "The bot enters only when a linked Telegram chat asks. The stop, target and lots stay this bot's own; a message never sets them.";

export const SIGNAL_STATUS_TEXT: Record<Mt5BotSignal["status"], string> = {
  queued: "Waiting for the bar to close",
  taken: "Taken",
  not_taken: "Not taken",
  expired: "Dropped",
  replaced: "Replaced",
};

export const SIGNAL_ACTION_TEXT: Record<Mt5BotSignal["action"], string> = {
  ENTER_LONG: "Enter long",
  ENTER_SHORT: "Enter short",
  EXIT: "Exit",
};

export const OUTCOME_TEXT: Record<Mt5DecisionOutcome, string> = {
  none: "No action",
  enter_long: "Enter long",
  enter_short: "Enter short",
  exit: "Exit",
  blocked: "Signal not taken",
  late: "Late, no action",
  gap: "Gap, no action",
  no_data: "Not enough bars",
  error: "Error",
  evaluating: "Deciding",
  interrupted: "Interrupted by a restart, no action",
};

/** A bot can be started from these states; pause and stop apply while it is live. */
export const canStart = (status: Mt5BotStatus): boolean => status === "stopped" || status === "error" || status === "paused";
export const isLive = (status: Mt5BotStatus): boolean => status === "starting" || status === "running" || status === "paused";

/** Seconds left on an approval, never below zero. `expiresAt` is the server's ISO time. */
export function secondsLeft(expiresAt: string, nowMs: number): number {
  const end = Date.parse(expiresAt);
  return Number.isNaN(end) ? 0 : Math.max(0, Math.ceil((end - nowMs) / 1000));
}

/** A signed amount of money as the API sent it, with an explicit plus for a gain. */
export function signedMoney(text: string, currency: string): string {
  const value = parse(text);
  const sign = value !== null && cmp(value, whole(0)) > 0 ? "+" : "";
  return `${sign}${text} ${currency}`.trim();
}

export type Tone = "up" | "down" | "neutral";

export function moneyTone(text: string): Tone {
  const value = parse(text);
  if (value === null) return "neutral";
  const side = cmp(value, whole(0));
  return side > 0 ? "up" : side < 0 ? "down" : "neutral";
}

const positive = (text: string): boolean => {
  const value = nonNegative(text);
  return value !== null && cmp(value, whole(0)) > 0;
};

const SHOWN_DECIMALS = 6;

/** A stored value for display: more than six decimals are rounded (the stored text keeps them all). */
export function shortValue(text: string): string {
  const value = parse(text);
  return value !== null && (text.split(".")[1] ?? "").length > SHOWN_DECIMALS ? fixed(value, SHOWN_DECIMALS) : text;
}

/** The values a decision stored, in the order they were computed, without the rule flags. */
export function valueRows(decision: Mt5Decision): { name: string; value: string }[] {
  return Object.entries(decision.values)
    .filter(([key]) => key !== "rules")
    .map(([name, value]) => ({ name, value: typeof value === "string" ? shortValue(value) : "--" }));
}

export function rulesHeld(decision: Mt5Decision): string[] {
  const rules = decision.values.rules;
  if (rules === undefined || rules === null || typeof rules === "string") return [];
  return Object.entries(rules).filter(([, held]) => held).map(([name]) => name.replace("_", " "));
}

/**
 * Entry and exit marks for the chart workspace, from the bot's own orders that were carried out. A mark
 * sits on the last bar that opened at or before the fill, and only on bars that are loaded, so a replay
 * never shows a mark for a bar it has not reached.
 */
export function botMarkers(orders: Mt5OrderRecord[], symbol: string, bars: Bar[]): SignalMarker[] {
  const times = bars.map((b) => Number(b.time));
  if (times.length === 0) return [];
  // A fill after the span of the last loaded bar belongs to a bar not on screen (a replay has not reached it).
  const last = times[times.length - 1];
  const end = times.length > 1 ? last + (last - times[times.length - 2]) : Infinity;
  const out: SignalMarker[] = [];
  for (const order of orders) {
    if (!order.source.startsWith("bot:") || order.symbol !== symbol || order.status !== "done" || order.finished_at === null || order.side === null) continue;
    if (order.action !== "market" && order.action !== "close_position") continue;
    const filled = Math.floor(Date.parse(order.finished_at) / 1000);
    if (Number.isNaN(filled) || filled < times[0] || filled >= end) continue;
    let time = times[0];
    for (const t of times) {
      if (t <= filled) time = t;
      else break;
    }
    const exit = order.action === "close_position";
    const up = order.side === "buy";
    out.push({
      time,
      position: up ? "belowBar" : "aboveBar",
      color: up ? SIGNAL_UP : SIGNAL_DOWN,
      shape: up ? "arrowUp" : "arrowDown",
      text: exit ? "BOT EXIT" : up ? "BOT BUY" : "BOT SELL",
    });
  }
  return out.sort((a, b) => a.time - b.time);
}

export interface FormState {
  versionId: string;
  symbol: string;
  timeframe: Mt5DeploymentBody["timeframe"];
  sizingMethod: Mt5DeploymentBody["sizing"]["method"];
  sizingValue: string;
  mode: Mt5BotMode;
  maxOpen: string;
  maxTrades: string;
  lossLimit: string;
  onStop: Mt5DeploymentBody["on_stop"];
  label: string;
  signalSource: Mt5SignalSource;
}

export const EMPTY_FORM: FormState = {
  versionId: "", symbol: "", timeframe: "M5", sizingMethod: "fixed_lots", sizingValue: "0.01", mode: "approval",
  maxOpen: "1", maxTrades: "", lossLimit: "", onStop: "keep", label: "", signalSource: "rules",
};

/** The request body from the form, or the first thing wrong with it. Amounts stay text. */
export function bodyFromForm(form: FormState): { body: Mt5DeploymentBody } | { error: string } {
  if (form.versionId === "") return { error: "Choose a strategy version." };
  if (form.symbol === "") return { error: "Choose a symbol." };
  if (!positive(form.sizingValue)) {
    return { error: form.sizingMethod === "fixed_lots" ? "Lots must be a number above zero." : "Risk percent must be a number above zero." };
  }
  if (!/^\d+$/.test(form.maxOpen) || Number(form.maxOpen) < 1 || Number(form.maxOpen) > 10) return { error: "Open positions must be a whole number from 1 to 10." };
  if (form.maxTrades !== "" && (!/^\d+$/.test(form.maxTrades) || Number(form.maxTrades) < 1)) return { error: "Trades per day must be a whole number, or empty for no limit." };
  if (form.lossLimit !== "" && !positive(form.lossLimit)) {
    return { error: "The daily loss limit must be an amount above zero, or empty for none." };
  }
  return {
    body: {
      strategy_version_id: form.versionId,
      symbol: form.symbol,
      timeframe: form.timeframe,
      sizing: { method: form.sizingMethod, value: form.sizingValue },
      mode: form.mode,
      max_open_positions: Number(form.maxOpen),
      max_trades_per_day: form.maxTrades === "" ? null : Number(form.maxTrades),
      daily_loss_limit: form.lossLimit === "" ? null : form.lossLimit,
      on_stop: form.onStop,
      label: form.label.trim(),
      signal_source: form.signalSource,
    },
  };
}
