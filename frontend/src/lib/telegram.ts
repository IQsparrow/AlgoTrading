import type { ConnectionState, ParseTest, TelegramConnection, TelegramRules, TelegramStatus } from "../api/telegram";
import type { BadgeVariant } from "../components/ui/Badge";
import { enumLabel } from "./format";

/** Pure helpers for the Telegram section of Signals (B-27). */

export const PAPER_NOTE =
  "Paper and MT5 demo only. A matching message is a request: it is decided when its bar closes, and every risk check still applies. A message never sets the size or the stop.";

/** The value of a link target in the picker: an MT5 bot carries this prefix, a paper deployment none. */
export const MT5_TARGET = "mt5:";
export const linkTarget = (value: string): { deployment_id: string } | { mt5_deployment_id: string } =>
  value.startsWith(MT5_TARGET) ? { mt5_deployment_id: value.slice(MT5_TARGET.length) } : { deployment_id: value };
export const targetValue = (link: { deployment_id: string | null; mt5_deployment_id: string | null }): string =>
  link.mt5_deployment_id !== null ? `${MT5_TARGET}${link.mt5_deployment_id}` : link.deployment_id ?? "";
export const TEST_NOTE = "Nothing is created by a test.";
export const AI_PARSE_WARNING = "Sends message text to your AI provider and uses your token budget.";
export const DELETE_CONNECTION_NOTE =
  "The saved token is removed, and your links, the chats seen and the message log are deleted too. This cannot be undone.";

export const MAX_WORDS = 20;
export const MAX_WORD_LENGTH = 60;

export type WordList = "enter_long" | "enter_short" | "exit" | "symbol_words" | "ignore_words";

export const WORD_LISTS: { key: WordList; label: string; hint: string }[] = [
  { key: "enter_long", label: "Enter long words", hint: "For example: buy, long. End a word with * for \"starts with\"." },
  { key: "enter_short", label: "Enter short words", hint: "For example: sell, short." },
  { key: "exit", label: "Exit words", hint: "For example: exit, close, book." },
  { key: "symbol_words", label: "Required symbol words", hint: "Optional. A message counts only if it has one of these." },
  { key: "ignore_words", label: "Ignore words", hint: "Optional. A message with one of these is skipped." },
];

export const EMPTY_RULES: TelegramRules = {
  enter_long: [], enter_short: [], exit: [], symbol_words: [], ignore_words: [], count_edited: false, count_forwarded: false, ai_parse: false,
};

/** Adds a word or phrase to a list, or says why it cannot be added. Matching ignores case. */
export function addWord(list: string[], raw: string): { list: string[]; error: string | null } {
  const word = raw.trim().replace(/\s+/g, " ");
  if (word === "") return { list, error: "Type a word or phrase first." };
  if (word.length > MAX_WORD_LENGTH) return { list, error: `Keep it to ${MAX_WORD_LENGTH} characters or fewer.` };
  if (word.replace(/\*$/, "").includes("*")) return { list, error: "A * is allowed only at the end of a word." };
  if (word === "*") return { list, error: "Add some letters before the *." };
  if (list.some((existing) => existing.toLowerCase() === word.toLowerCase())) return { list, error: "That is already in the list." };
  if (list.length >= MAX_WORDS) return { list, error: `A list holds at most ${MAX_WORDS} entries.` };
  return { list: [...list, word], error: null };
}

export function removeWord(list: string[], word: string): string[] {
  return list.filter((existing) => existing !== word);
}

/** What stops these rules from being saved, or null. */
export function rulesProblem(rules: TelegramRules): string | null {
  const keywords = rules.enter_long.length + rules.enter_short.length + rules.exit.length;
  if (keywords === 0 && !rules.ai_parse) return "Add at least one enter or exit word.";
  return null;
}

export function sameRules(a: TelegramRules, b: TelegramRules): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

/** A chat id is a whole number; groups and channels are negative. */
export function parseChatId(raw: string): number | null {
  const text = raw.trim();
  if (!/^-?\d{1,19}$/.test(text)) return null;
  const value = Number(text);
  return Number.isSafeInteger(value) && value !== 0 ? value : null;
}

const OUTCOME_TEXT: Record<string, string> = {
  signal: "Signal created",
  matched: "Would create a signal",
  duplicate: "Already read",
  no_match: "No keyword matched",
  ignored: "Has an ignore word",
  symbol_missing: "Symbol word missing",
  ambiguous: "More than one action matched",
  no_text: "No text",
  edited_skipped: "Edited message skipped",
  forwarded_skipped: "Forwarded message skipped",
  stale: "Too old when read",
  rate_limited: "Too many signals",
  refused: "Refused by the signals path",
  deployment_paused: "Deployment paused",
  deployment_missing: "Deployment missing",
  rules_invalid: "Rules invalid",
  ai_unclear: "AI could not tell",
  ai_unavailable: "AI unavailable",
};

/** Unknown outcomes are shown as they come, as words. */
export function outcomeLabel(outcome: string): string {
  return OUTCOME_TEXT[outcome] ?? enumLabel(outcome);
}

export function outcomeBadge(outcome: string): BadgeVariant {
  if (outcome === "signal" || outcome === "matched") return "reviewed";
  if (["rate_limited", "refused", "deployment_paused", "deployment_missing", "rules_invalid", "ai_unavailable", "ambiguous"].includes(outcome)) return "review";
  return "status";
}

export function testSummary(result: ParseTest): string {
  const action = result.action ? enumLabel(result.action) : null;
  const matched = result.matched.length > 0 ? ` Matched: ${result.matched.join(", ")}.` : "";
  const ai = result.ai_would_be_asked ? " The AI parse would be asked." : "";
  return `${outcomeLabel(result.outcome)}${action ? ` · ${action}` : ""}.${matched}${ai}`;
}

const STATE_TEXT: Record<ConnectionState, string> = {
  ok: "",
  unauthorized: "Telegram refused the token. Save it again.",
  conflict: "Another program is reading this bot's messages. Only this app may read them.",
  unreadable: "The saved token cannot be read on this server. Save it again.",
  error: "The reader could not reach Telegram.",
};

/** A banner for a connection that is not healthy, or null. `last_error` is outside text: plain text only. */
export function connectionProblem(connection: TelegramConnection | null): string | null {
  if (connection === null || connection.state === "ok") return null;
  const base = STATE_TEXT[connection.state as ConnectionState] ?? `Connection state: ${enumLabel(connection.state)}.`;
  const detail = (connection.last_error ?? "").trim();
  return detail !== "" && connection.state === "error" ? `${base} ${detail}` : base;
}

export interface StatusLine {
  tone: "green" | "amber" | "grey" | "red";
  text: string;
}

/** The reader status strip. `at` formats an instant for display. */
export function readerStatus(status: TelegramStatus | null, failed: boolean, at: (iso: string) => string): StatusLine {
  if (failed) return { tone: "red", text: "Reader status unavailable" };
  if (status === null) return { tone: "grey", text: "Checking the reader..." };
  if (!status.enabled) return { tone: "grey", text: "Reader off — the owner turns it on in .env" };
  if (status.connection === null) return { tone: "grey", text: "Reader on — no bot connected" };
  if (status.connection.state !== "ok") return { tone: "red", text: `Reader on — ${enumLabel(status.connection.state).toLowerCase()}` };
  if (!status.poller.running) return { tone: "amber", text: "Reader on — not running yet" };
  const last = status.connection.last_ok_at;
  return { tone: "green", text: last ? `Reader running · last read ${at(last)} IST` : "Reader running · nothing read yet" };
}
