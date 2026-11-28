import { describe, expect, it } from "vitest";
import type { ImportResult, ImporterInfo, RiskEvidence, TradeDescription } from "../api/strategyImport";
import {
  aiStop, aiUsageText, analyserConfidence, barRows, descriptionRows, exitReasonsText, optionsBody, optionsMissing, percentText, riskRows, tradeHistorySummary,
} from "./botAnalysis";

const importer = (options: ImporterInfo["options"]): ImporterInfo => ({
  id: "trade_history", name: "Trades", kinds: ["csv"], markets: ["india"], help: "", uses_ai: false, max_bytes: 100, example: "", options,
});
const trades = importer([
  { name: "instrument_id", label: "Instrument", required: true, help: "", choices: [] },
  { name: "timeframe", label: "Bar size", required: true, help: "", choices: ["5m", "15m"] },
]);
const text = importer([{ name: "ai_consent", label: "Send", required: false, help: "", choices: ["yes"] }]);

const result = (over: Partial<ImportResult>): ImportResult => ({
  importer_id: "bot_text", filename: "", valid: false, dsl_json: null, errors: [], notes: [], unmapped: [], confidence: "none", summary: {}, saved: false, ...over,
});

describe("options", () => {
  it("sends only declared options that have a value", () => {
    expect(optionsBody(trades, { instrument_id: "i1", timeframe: "", other: "x" })).toEqual({ instrument_id: "i1" });
    expect(optionsBody(importer(undefined), { a: "b" })).toBeUndefined();
  });

  it("blocks Run while a required option is empty, and until the AI consent box is ticked", () => {
    expect(optionsMissing(trades, { instrument_id: "i1" })).toBe(true);
    expect(optionsMissing(trades, { instrument_id: "i1", timeframe: "5m" })).toBe(false);
    expect(optionsMissing(text, {})).toBe(true);
    expect(optionsMissing(text, { ai_consent: "yes" })).toBe(false);
    expect(optionsMissing(importer(undefined), {})).toBe(false);
  });
});

describe("confidence wording", () => {
  it("uses the analyser wording only for analysers", () => {
    expect(analyserConfidence("trade_history", "medium")?.label).toBe("Medium — a strong fit, still a hypothesis");
    expect(analyserConfidence("bot_text", "low")?.label).toBe("Low — weak or partial fit");
    expect(analyserConfidence("rules_json", "medium")).toBeNull();
  });
});

const description: TradeDescription = {
  count: 30, long: 20, short: 10, first_entry: "2026-01-05T04:00:00+00:00", last_exit: "2026-02-05T09:00:00+00:00", trading_days: 22,
  holding_minutes: { min: 5, median: 45, p90: 120, max: 300 }, same_day: { count: 28, all: false },
  entries_by_hour_ist: { "09": 10, "10": 5 }, entries_by_weekday: { Mon: 6, Tue: 3 },
  wins: 15, losses: 14, flat: 1, win_rate: "0.52", median_gain_pct: "0.80", median_loss_pct: null,
};

describe("trade facts", () => {
  it("shows a row per fact with IST times, percent and dashes for missing values", () => {
    const rows = Object.fromEntries(descriptionRows(description).map((r) => [r.label, r.value]));
    expect(rows["Trades"]).toBe("30 (20 long, 10 short)");
    expect(rows["First entry (IST)"]).toContain("9:30");
    expect(rows["Closed the same day"]).toBe("28 of 30");
    expect(rows["Win rate"]).toBe("52%");
    expect(rows["Typical gain"]).toBe("0.80%");
    expect(rows["Typical loss"]).toBe("--");
    expect(descriptionRows({ ...description, same_day: { count: 30, all: true } }).find((r) => r.label === "Closed the same day")?.value).toBe("All trades");
  });

  it("scales bar rows to the largest count and labels them", () => {
    expect(barRows({ "10": 5, "09": 10 }, (h) => `${h}:00`, true)).toEqual([
      { key: "09:00", count: 10, width: 100 }, { key: "10:00", count: 5, width: 50 },
    ]);
    expect(barRows({})).toEqual([]);
    expect(percentText("x")).toBe("--");
  });
});

describe("risk evidence", () => {
  const evidence: RiskEvidence = {
    stop: { found: true, of: 30, strength: "moderate", value_pct: "0.50", at_level: 21, share: "0.70", beyond: 1 },
    target: { found: false, of: 12, strength: "none" },
    reward_ratio: "2.00",
    time_exit: { found: true, strength: "strong", time: "15:15", exits_at_time: 9, of: 10 },
    session: { found: true, earliest_entry: "09:20", latest_entry: "14:00", start: "09:15", end: "14:30" },
    sizing: { found: true, fixed_quantity: 50 },
    exit_reasons: { stop: 12, target: 8, other: 4 },
  };

  it("writes one row per setting, found or not clear", () => {
    const rows = Object.fromEntries(riskRows(evidence).map((r) => [r.label, r.value]));
    expect(rows["Stop"]).toBe("Found: 0.50% (21 of 30 losses, moderate)");
    expect(rows["Target"]).toBe("Not clear — default used");
    expect(rows["Reward to risk"]).toBe("2.00 to 1");
    expect(rows["Time exit"]).toContain("15:15 IST (9 of 10");
    expect(rows["Session"]).toBe("Found: entries from 09:20 to 14:00 IST, draft session 09:15–14:30");
    expect(rows["Size"]).toBe("Found: fixed quantity 50");
  });

  it("falls back when evidence is missing and lists how the trades ended", () => {
    const none = riskRows({ ...evidence, stop: { found: false, of: 0, strength: "none" }, reward_ratio: undefined, time_exit: { found: false, strength: "none" }, session: { found: false }, sizing: { found: false } });
    expect(none.map((r) => r.label)).not.toContain("Reward to risk");
    expect(none.every((r) => r.value === "Not clear — default used")).toBe(true);
    expect(exitReasonsText(evidence.exit_reasons)).toBe("Stop 12 · Target 8 · Other 4");
    expect(exitReasonsText(undefined)).toBe("");
  });
});

describe("reading a result", () => {
  it("reads the trade_history summary only when it has a description", () => {
    expect(tradeHistorySummary(result({ importer_id: "trade_history", summary: { description, trades: 30 } }))?.trades).toBe(30);
    expect(tradeHistorySummary(result({ importer_id: "trade_history", summary: {} }))).toBeNull();
    expect(tradeHistorySummary(result({ importer_id: "signal_list", summary: { description } }))).toBeNull();
  });

  it("tells which AI stops offer settings or a retry", () => {
    const stopped = (status: string, extra: Record<string, unknown> = {}) =>
      result({ errors: [{ path: "source", message: "Stopped." }], summary: { ai: { status }, ...extra } });
    expect(aiStop(stopped("not_configured"))).toMatchObject({ settings: true, retry: false, message: "Stopped." });
    expect(aiStop(stopped("budget_exceeded"))?.settings).toBe(true);
    expect(aiStop(stopped("provider_error", { retryable: true }))).toMatchObject({ settings: false, retry: true });
    expect(aiStop(stopped("provider_error", { retryable: false }))?.retry).toBe(false);
    expect(aiStop(stopped("ok"))).toBeNull();
    expect(aiStop(result({ importer_id: "signal_list", summary: { ai: { status: "refused" } } }))).toBeNull();
  });

  it("words the token usage", () => {
    expect(aiUsageText(result({ summary: { ai: { status: "ok", usage: { input_tokens: 1200, output_tokens: 300, calls: 1 } } } }))).toBe("1,200 input and 300 output tokens in 1 call");
    expect(aiUsageText(result({ summary: { ai: { status: "ok" } } }))).toBe("");
  });
});
