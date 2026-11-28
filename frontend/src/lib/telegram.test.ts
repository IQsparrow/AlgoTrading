import { describe, expect, it } from "vitest";
import type { TelegramConnection, TelegramStatus } from "../api/telegram";
import {
  EMPTY_RULES, addWord, connectionProblem, outcomeBadge, outcomeLabel, parseChatId, readerStatus, removeWord, rulesProblem, sameRules, testSummary,
} from "./telegram";

const connection = (state: string, lastError: string | null = null): TelegramConnection => ({
  id: "c1", reader_id: "bot_api", reader_name: "Telegram bot", account_key: "bot:1", account_name: "@signals_bot", secrets_set: ["bot_token"],
  secrets_readable: true, state, last_error: lastError, last_poll_at: null, last_ok_at: "2026-11-27T09:30:00+00:00", retry_at: null, created_at: "", updated_at: "",
});
const status = (over: Partial<TelegramStatus> = {}): TelegramStatus => ({
  enabled: true, poll_seconds: 5, max_message_age_seconds: 120, poller: { running: true, owns_lock: true, last_run_at: null, last_error: null },
  connection: connection("ok"), links: { total: 1, enabled: 1 }, log_retention: { days: 14, rows: 5000 }, ...over,
});

describe("word lists", () => {
  it("adds a trimmed word once, whatever the case", () => {
    expect(addWord([], "  buy   now ")).toEqual({ list: ["buy now"], error: null });
    expect(addWord(["Buy"], "buy").error).toBe("That is already in the list.");
    expect(addWord(["a"], "long*")).toEqual({ list: ["a", "long*"], error: null });
  });

  it("refuses empty, too long, a star in the middle, a lone star and a full list", () => {
    expect(addWord([], "   ").error).toBe("Type a word or phrase first.");
    expect(addWord([], "x".repeat(61)).error).toContain("60 characters");
    expect(addWord([], "bu*y").error).toContain("only at the end");
    expect(addWord([], "*").error).toContain("letters before");
    const full = Array.from({ length: 20 }, (_, i) => `w${i}`);
    expect(addWord(full, "one more").error).toContain("at most 20");
    expect(addWord(full, "one more").list).toBe(full);
  });

  it("removes exactly the word asked for", () => {
    expect(removeWord(["buy", "Buy", "sell"], "Buy")).toEqual(["buy", "sell"]);
  });
});

describe("rules", () => {
  it("needs a keyword unless the AI parse is on", () => {
    expect(rulesProblem(EMPTY_RULES)).toBe("Add at least one enter or exit word.");
    expect(rulesProblem({ ...EMPTY_RULES, symbol_words: ["NIFTY"] })).not.toBeNull();
    expect(rulesProblem({ ...EMPTY_RULES, exit: ["close"] })).toBeNull();
    expect(rulesProblem({ ...EMPTY_RULES, ai_parse: true })).toBeNull();
  });

  it("compares rules by value", () => {
    expect(sameRules({ ...EMPTY_RULES, exit: ["a"] }, { ...EMPTY_RULES, exit: ["a"] })).toBe(true);
    expect(sameRules({ ...EMPTY_RULES, exit: ["a"] }, { ...EMPTY_RULES, exit: ["b"] })).toBe(false);
  });

  it("reads a chat id as a whole number, negative for groups", () => {
    expect(parseChatId(" -1001234567890 ")).toBe(-1001234567890);
    expect(parseChatId("42")).toBe(42);
    for (const bad of ["", "0", "abc", "1.5", "-", "12345678901234567890"]) expect(parseChatId(bad)).toBeNull();
  });
});

describe("outcomes", () => {
  it("names known outcomes and shows unknown ones as words", () => {
    expect(outcomeLabel("signal")).toBe("Signal created");
    expect(outcomeLabel("symbol_missing")).toBe("Symbol word missing");
    expect(outcomeLabel("SOMETHING_NEW")).toBe("Something new");
    expect([outcomeBadge("signal"), outcomeBadge("refused"), outcomeBadge("no_match")]).toEqual(["reviewed", "review", "status"]);
  });

  it("summarises a dry run", () => {
    const base = { detail: "", would_create_signal: true, ai_would_be_asked: false, signal_created: false as const };
    expect(testSummary({ ...base, outcome: "matched", action: "ENTER_LONG", matched: ["buy", "long*"] })).toBe("Would create a signal · Enter long. Matched: buy, long*.");
    expect(testSummary({ ...base, outcome: "no_match", action: null, matched: [], would_create_signal: false, ai_would_be_asked: true })).toBe("No keyword matched. The AI parse would be asked.");
  });
});

describe("status", () => {
  const at = () => "15:00";

  it("explains each reader state", () => {
    expect(readerStatus(null, true, at)).toEqual({ tone: "red", text: "Reader status unavailable" });
    expect(readerStatus(null, false, at).text).toBe("Checking the reader...");
    expect(readerStatus(status({ enabled: false }), false, at)).toEqual({ tone: "grey", text: "Reader off — the owner turns it on in .env" });
    expect(readerStatus(status({ connection: null }), false, at).text).toBe("Reader on — no bot connected");
    expect(readerStatus(status({ connection: connection("unauthorized") }), false, at)).toEqual({ tone: "red", text: "Reader on — unauthorized" });
    expect(readerStatus(status({ poller: { running: false, owns_lock: false, last_run_at: null, last_error: null } }), false, at).tone).toBe("amber");
    expect(readerStatus(status(), false, at)).toEqual({ tone: "green", text: "Reader running · last read 15:00 IST" });
  });

  it("gives a banner only for an unhealthy connection", () => {
    expect(connectionProblem(null)).toBeNull();
    expect(connectionProblem(connection("ok", "old"))).toBeNull();
    expect(connectionProblem(connection("unauthorized", "401"))).toBe("Telegram refused the token. Save it again.");
    expect(connectionProblem(connection("error", "timeout after 10 s"))).toBe("The reader could not reach Telegram. timeout after 10 s");
    expect(connectionProblem(connection("brand_new"))).toBe("Connection state: Brand new.");
  });
});
