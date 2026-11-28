// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../api/strategyImport";
import type { ImportResult, ImporterInfo } from "../api/strategyImport";
import { StrategyImportDrawer } from "./StrategyImportDrawer";

vi.mock("../api/strategyImport", () => ({ listImporters: vi.fn(), runImporter: vi.fn() }));
vi.mock("./InstrumentPicker", () => ({
  InstrumentPicker: ({ label, onSelect }: { label: string; onSelect: (i: { id: string; symbol: string }) => void }) => (
    <button type="button" onClick={() => onSelect({ id: "inst-1", symbol: "NIFTY" })}>Pick {label}</button>
  ),
}));

const history: ImporterInfo = {
  id: "trade_history", name: "Trade history", kinds: ["csv"], markets: ["india"], help: "Guess the rules from trades.", uses_ai: false, max_bytes: 5000, example: "entry_time,exit_time",
  options: [
    { name: "instrument_id", label: "Instrument", required: true, help: "", choices: [] },
    { name: "timeframe", label: "Bar size", required: true, help: "The bar size the bot works on.", choices: ["5m", "15m"] },
  ],
};
const botText: ImporterInfo = {
  id: "bot_text", name: "Bot description", kinds: ["text", "json"], markets: ["india"], help: "Plain text.", uses_ai: true, max_bytes: 5000, example: "",
  options: [{ name: "ai_consent", label: "Send this text to my AI provider", required: false, help: "", choices: ["yes"] }],
};
const list = (items: ImporterInfo[]) => ({ items, limits: { max_bytes: 262144 }, kinds: ["csv", "text", "json"] as api.ImportKind[], markets: ["india"] as api.ImportMarket[], reserved_ids: [] });

const dsl = { dsl_schema_version: "1.5", meta: { name: "Guessed" } };
const result = (over: Partial<ImportResult> = {}): ImportResult => ({
  importer_id: "trade_history", filename: "", valid: true, dsl_json: dsl, errors: [], notes: ["This is a guess."], unmapped: [], confidence: "medium", summary: {}, saved: false, ...over,
});

const description = {
  count: 30, long: 20, short: 10, first_entry: "2026-01-05T04:00:00+00:00", last_exit: "2026-02-05T09:00:00+00:00", trading_days: 22,
  holding_minutes: { min: 5, median: 45, p90: 120, max: 300 }, same_day: { count: 30, all: true },
  entries_by_hour_ist: { "09": 10, "10": 5 }, entries_by_weekday: { Mon: 6 },
  wins: 15, losses: 14, flat: 1, win_rate: "0.52", median_gain_pct: "0.80", median_loss_pct: "0.50",
};
const candidate = (rank: number, label: string, tier: "strong" | "weak" | "none") => ({
  rank, key: `k${rank}`, label, entries: 20, matched: 15 - rank, recall: "0.70", signals: 40, unmatched_signals: 12, precision: "0.40", score: "0.55", expected_by_chance: "6.50", z: "3.10", same_bar: 8, lag_bars: { "1": 4 }, tier,
});
const fullSummary = {
  instrument: { id: "inst-1", symbol: "NIFTY" }, timeframe: "5m", rows: 31, trades: 30, skipped_rows: 1, min_trades: 20, description,
  risk_evidence: {
    stop: { found: true, of: 14, strength: "moderate", value_pct: "0.50", at_level: 9 }, target: { found: false, of: 15, strength: "none" },
    time_exit: { found: false, strength: "none" }, session: { found: false }, sizing: { found: false }, exit_reasons: { stop: 9, other: 21 },
  },
  coverage: { bars: 900, first_bar: "2026-01-05T03:45:00+00:00", last_bar: "2026-02-05T09:55:00+00:00", trades_covered: 27, trades_not_covered: 3 },
  entry_search: {
    candidates_tried: 120, max_candidates: 200, tolerance_bars: 2, confidence: "medium", confidence_reason: "One long rule fits well.",
    sides: {
      long: { trades: 20, compared: 20, proposed: true, tier: "strong", candidates: [candidate(1, "RSI(14) crosses above 30", "strong"), candidate(2, "Close above EMA(20)", "weak")] },
      short: { trades: 10, compared: 10, proposed: false, tier: "none", reason: "nothing beat chance", candidates: [candidate(1, "RSI(14) crosses below 70", "none")] },
    },
  },
};

beforeEach(() => vi.mocked(api.listImporters).mockResolvedValue(list([history, botText])));
afterEach(() => { cleanup(); vi.resetAllMocks(); });

async function open(extra: { onOpenAiSettings?: () => void } = {}) {
  const onLoad = vi.fn();
  const onClose = vi.fn();
  render(<StrategyImportDrawer open onClose={onClose} onLoad={onLoad} {...extra} />);
  await screen.findByRole("group", { name: "Importer" });
  return { onLoad, onClose };
}
const paste = (text: string) => fireEvent.change(screen.getByLabelText("Paste the source"), { target: { value: text } });
const runButton = () => screen.getByRole("button", { name: "Run import" }) as HTMLButtonElement;
const card = (name: RegExp) => within(screen.getByRole("group", { name: "Importer" })).getByRole("button", { name });

describe("trade history: inputs", () => {
  it("asks for the instrument and bar size, and keeps Run off until both are chosen", async () => {
    vi.mocked(api.runImporter).mockResolvedValue(result());
    await open();
    expect(screen.getByText(/Pick the instrument the bot traded/)).toBeTruthy();
    expect(screen.getByText("The bar size the bot works on.")).toBeTruthy();
    paste("entry_time,exit_time");
    expect(runButton().disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Pick Instrument" }));
    expect(runButton().disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Bar size"), { target: { value: "15m" } });
    expect(runButton().disabled).toBe(false);
    fireEvent.click(runButton());
    await screen.findByRole("region", { name: "Import result" });
    expect(api.runImporter).toHaveBeenCalledWith("trade_history", { kind: "csv", content: "entry_time,exit_time", market: "india", options: { instrument_id: "inst-1", timeframe: "15m" } });
  });

  it("forgets the chosen options when another importer is picked", async () => {
    await open();
    fireEvent.change(screen.getByLabelText("Bar size"), { target: { value: "5m" } });
    fireEvent.click(card(/Bot description/));
    fireEvent.click(card(/Trade history/));
    expect((screen.getByLabelText("Bar size") as HTMLSelectElement).value).toBe("");
  });
});

describe("trade history: result", () => {
  async function runFull(over: Partial<ImportResult> = {}) {
    vi.mocked(api.runImporter).mockResolvedValue(result({ summary: fullSummary, ...over }));
    const handlers = await open();
    paste("entry_time,exit_time");
    fireEvent.click(screen.getByRole("button", { name: "Pick Instrument" }));
    fireEvent.change(screen.getByLabelText("Bar size"), { target: { value: "5m" } });
    fireEvent.click(runButton());
    await screen.findByRole("region", { name: "Import result" });
    return handlers;
  }

  it("warns it is a hypothesis, words the confidence, and shows facts, risk evidence and coverage", async () => {
    await runFull();
    const review = screen.getByRole("region", { name: "Import result" });
    expect(within(review).getByText(/hypothesis about the bot, not its actual logic/)).toBeTruthy();
    expect(within(review).getByText("Medium — a strong fit, still a hypothesis")).toBeTruthy();
    const facts = within(screen.getByRole("region", { name: "Trade facts" }));
    expect(facts.getByText("30 (20 long, 10 short)")).toBeTruthy();
    expect(facts.getByText("All trades")).toBeTruthy();
    expect(facts.getByText("52%")).toBeTruthy();
    const bars = within(screen.getByRole("group", { name: "Entries by hour (IST)" }));
    expect(bars.getByText("09:00")).toBeTruthy();
    const risk = within(screen.getByRole("region", { name: "Risk evidence" }));
    expect(risk.getByText("Found: 0.50% (9 of 14 losses, moderate)")).toBeTruthy();
    expect(risk.getAllByText("Not clear — default used").length).toBeGreaterThan(0);
    expect(within(review).getByText("How trades ended: Stop 9 · Other 21")).toBeTruthy();
    expect(within(review).getByText("3 trades fall outside the stored bars and were not compared.")).toBeTruthy();
    expect(within(review).getByText(/Bars stored: 900 from .* IST to .* IST\. 27 of 30 trades are covered\./).textContent).not.toContain("IST IST");
  });

  it("ranks the entry rules per side, marks the one used, and says when none is proposed", async () => {
    await runFull();
    const long = within(screen.getByRole("region", { name: "Entry rules tested, long" }));
    const rows = long.getAllByRole("row");
    expect(within(rows[1]!).getByText("RSI(14) crosses above 30")).toBeTruthy();
    expect(within(rows[1]!).getByText("Used in the draft")).toBeTruthy();
    expect(within(rows[1]!).getByText("Strong")).toBeTruthy();
    expect(within(rows[1]!).getByText("14 of 20")).toBeTruthy();
    expect(long.queryAllByText("Used in the draft")).toHaveLength(1);
    const short = within(screen.getByRole("region", { name: "Entry rules tested, short" }));
    expect(short.queryByText("Used in the draft")).toBeNull();
    expect(short.getByText("No better than chance")).toBeTruthy();
    expect(screen.getByText(/No rule proposed for this side: nothing beat chance/)).toBeTruthy();
    expect(screen.getAllByText(/120 rules were tried\. The more rules are tried, the more likely one fits by chance\./)).toHaveLength(2);
  });

  it("loads the draft only when pressed", async () => {
    const { onLoad } = await runFull();
    expect(onLoad).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Load into editor" }));
    expect(onLoad).toHaveBeenCalledWith(dsl);
  });

  it("shows the reason and the description, and no Load button, when the run stopped early", async () => {
    await runFull({
      dsl_json: null, valid: false, confidence: "none", notes: [], errors: [{ path: "source", message: "Only 12 trades were found; at least 20 are needed." }],
      summary: { instrument: { id: "inst-1", symbol: "NIFTY" }, timeframe: "5m", rows: 12, trades: 12, skipped_rows: 0, min_trades: 20, description },
    });
    expect(screen.getAllByText("Only 12 trades were found; at least 20 are needed.")).toHaveLength(1);
    expect(screen.getByRole("region", { name: "Trade facts" })).toBeTruthy();
    expect(screen.queryByRole("region", { name: "Risk evidence" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Load into editor" })).toBeNull();
    expect(screen.getByText("No draft")).toBeTruthy();
  });

  it("says the reason once, and shows no empty coverage line, when no bars cover the trades", async () => {
    const reason = "NIFTY has no 5m bars covering these trades";
    await runFull({
      dsl_json: null, valid: false, confidence: "none", notes: ["Read 30 trades.", `No draft was made: ${reason}`], errors: [{ path: "source", message: reason }],
      summary: { ...fullSummary, coverage: { bars: 0, first_bar: "", last_bar: "", trades_covered: 0, trades_not_covered: 30 }, entry_search: undefined },
    });
    expect(screen.getAllByText(new RegExp(reason))).toHaveLength(1);
    expect(screen.queryByText(/Bars stored/)).toBeNull();
    expect(screen.getByText("Read 30 trades.")).toBeTruthy();
  });
});

describe("bot description (AI)", () => {
  const consent = () => screen.getByLabelText("Send this text to my AI provider") as HTMLInputElement;
  const aiResult = (over: Partial<ImportResult>) => result({ importer_id: "bot_text", ...over });

  async function runText(over: Partial<ImportResult>, extra: { onOpenAiSettings?: () => void } = {}) {
    vi.mocked(api.runImporter).mockResolvedValue(aiResult(over));
    const handlers = await open(extra);
    fireEvent.click(card(/Bot description/));
    paste("Buys the dip.");
    fireEvent.click(consent());
    fireEvent.click(runButton());
    await screen.findByRole("region", { name: "Import result" });
    return handlers;
  }

  it("shows the consent warning and keeps Run off until the box is ticked, then sends 'yes'", async () => {
    vi.mocked(api.runImporter).mockResolvedValue(aiResult({}));
    await open();
    fireEvent.click(card(/Bot description/));
    expect(screen.getByText(/This text will be sent to your AI provider\. Remove keys and account numbers first/)).toBeTruthy();
    paste("Buys the dip.");
    expect(consent().checked).toBe(false);
    expect(runButton().disabled).toBe(true);
    fireEvent.click(consent());
    expect(runButton().disabled).toBe(false);
    fireEvent.click(runButton());
    await waitFor(() => expect(api.runImporter).toHaveBeenCalledWith("bot_text", { kind: "text", content: "Buys the dip.", market: "india", options: { ai_consent: "yes" } }));
    fireEvent.click(consent());
    expect(runButton().disabled).toBe(true);
  });

  it("shows the model's words as plain text and the token usage", async () => {
    await runText({ notes: ["This is a guess.", "AI: it buys <b>dips</b> [x](http://evil.example)"], summary: { characters: 13, ai: { status: "ok", usage: { input_tokens: 800, output_tokens: 200, calls: 1 } } } });
    const review = screen.getByRole("region", { name: "Import result" });
    expect(within(review).getByText("AI: it buys <b>dips</b> [x](http://evil.example)")).toBeTruthy();
    expect(review.querySelector("b")).toBeNull();
    expect(review.querySelector("a")).toBeNull();
    expect(within(review).getByText("AI used 800 input and 200 output tokens in 1 call.")).toBeTruthy();
    expect(within(review).getByText("AI commentary")).toBeTruthy();
    expect(within(review).getByText(/hypothesis about the bot/)).toBeTruthy();
  });

  it("links to Settings → AI when no provider is set up, and closes the drawer", async () => {
    const onOpenAiSettings = vi.fn();
    const { onClose } = await runText({
      dsl_json: null, valid: false, confidence: "none", notes: ["No AI provider is set up.", "Nothing was drafted."],
      errors: [{ path: "source", message: "No AI provider is set up." }], summary: { characters: 13, ai: { status: "not_configured" } },
    }, { onOpenAiSettings });
    expect(screen.getAllByText("No AI provider is set up.")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Open Settings → AI" }));
    expect(onOpenAiSettings).toHaveBeenCalled();
    expect(onClose).toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Load into editor" })).toBeNull();
  });

  it("offers Retry only for a retryable provider error, and runs again", async () => {
    await runText({
      dsl_json: null, valid: false, confidence: "none", notes: [], errors: [{ path: "source", message: "The AI provider could not answer: timeout" }],
      summary: { characters: 13, retryable: true, ai: { status: "provider_error" } },
    });
    expect(screen.queryByRole("button", { name: "Open Settings → AI" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(api.runImporter).toHaveBeenCalledTimes(2));
  });

  it("does not offer Retry when the provider error is not retryable", async () => {
    await runText({
      dsl_json: null, valid: false, confidence: "none", notes: [], errors: [{ path: "source", message: "The AI provider could not answer: bad key" }],
      summary: { characters: 13, retryable: false, ai: { status: "provider_error" } },
    });
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  });
});
