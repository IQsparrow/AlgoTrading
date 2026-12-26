// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { StrategyDsl, StrategyTemplate } from "../api/types";
import { getFlowConditions } from "../api/orderflowStrategy";
import * as api from "../api/strategies";
import * as ai from "../api/ai";
import * as imp from "../api/strategyImport";
import { FLOW_METRICS } from "../test/flowMetrics";
import { StrategyStudio } from "./StrategyStudio";

vi.mock("../api/orderflowStrategy", () => ({ getFlowConditions: vi.fn() }));
vi.mock("../api/ai", () => ({ draftStrategy: vi.fn() }));
vi.mock("../api/strategyImport", () => ({ listImporters: vi.fn(), runImporter: vi.fn() }));
vi.mock("reactflow", () => ({ default: () => null, Background: () => null, Controls: () => null }));
vi.mock("reactflow/dist/style.css", () => ({}));
vi.mock("../api/strategies", () => ({ createStrategy: vi.fn(), listStrategies: vi.fn(), listTemplates: vi.fn(),
  listVersions: vi.fn(), saveVersion: vi.fn(), validateDsl: vi.fn() }));

const dsl: StrategyDsl = {
  dsl_schema_version: "1.2",
  meta: { name: "EMA test" },
  context: { timeframe: "5m", session_filter: { start: "09:20", end: "15:00" } },
  indicators: [{ id: "ema9", type: "EMA", params: { period: 9 } }],
  entry: { type: "group", op: "AND", conditions: [{ type: "compare", left: "close", op: ">", right: "ema9" }] },
  exit: { type: "group", op: "OR", conditions: [{ type: "compare", left: "close", op: "<", right: "ema9" }] },
  risk: { position_sizing: { method: "percent_capital", value: "10" }, stop_loss: { method: "percent", value: "1" } },
};
const templates: StrategyTemplate[] = [
  { id: "t1", name: "EMA cross", description: "", dsl_json: dsl },
  { id: "t2", name: "Options buy", description: "", dsl_json: dsl },
  { id: "manual_signals", name: "Manual and outside signals (risk settings only)", category: "signals", description: "Outside signals", dsl_json: { ...dsl, dsl_schema_version: "1.3", context: { ...dsl.context, exit_time: "15:15" } } },
];

function json(): StrategyDsl {
  return JSON.parse((screen.getByLabelText("Strategy DSL") as HTMLTextAreaElement).value) as StrategyDsl;
}
async function ready() { await screen.findByText("New from template"); if (screen.queryByRole("button", { name: "Create and save" })) fireEvent.click(screen.getByRole("tab", { name: "Form" })); await waitFor(() => expect(screen.getByLabelText("Name")).toBeTruthy()); }

beforeEach(() => {
  vi.mocked(api.listTemplates).mockResolvedValue(templates);
  vi.mocked(api.listStrategies).mockResolvedValue([{ id: "s1", name: "My strategy", description: "", created_at: "" }]);
  vi.mocked(api.listVersions).mockResolvedValue([]);
  vi.mocked(api.validateDsl).mockResolvedValue({ valid: true, errors: [] });
});
afterEach(() => { cleanup(); vi.resetAllMocks(); });

describe("Strategies editor", () => {
  it("starts on the guided builder, which creates the strategy and saves version 1", async () => {
    vi.mocked(api.createStrategy).mockResolvedValue({ id: "s2", name: "Trend", description: "", created_at: "" });
    vi.mocked(api.saveVersion).mockResolvedValue({ id: "v9", version_int: 1 } as never);
    render(<StrategyStudio />);
    fireEvent.change(await screen.findByLabelText("Strategy name"), { target: { value: "Trend" } });
    fireEvent.click(screen.getByRole("button", { name: "Create and save" }));
    await waitFor(() => expect(api.saveVersion).toHaveBeenCalledWith("s2", expect.objectContaining({ meta: { name: "Trend" } })));
    expect(await screen.findByText(/saved v1/)).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Form" }).getAttribute("aria-selected")).toBe("true");
  });

  it("creates nothing when the guided document is refused, and shows it in the form", async () => {
    vi.mocked(api.validateDsl).mockResolvedValue({ valid: false, errors: [{ path: "risk.stop_loss.value", message: "too big" }] });
    render(<StrategyStudio />);
    fireEvent.change(await screen.findByLabelText("Strategy name"), { target: { value: "Bad" } });
    fireEvent.click(screen.getByRole("button", { name: "Create and save" }));
    expect(await screen.findByText(/Not saved: 1 issue/)).toBeTruthy();
    expect(api.createStrategy).not.toHaveBeenCalled();
    expect((screen.getByLabelText("Name") as HTMLInputElement).value).toBe("Bad");
  });

  it("turns the premium breakout on in the form and hides the rules it does not read", async () => {
    render(<StrategyStudio />); await ready();
    fireEvent.click(screen.getByRole("button", { name: "Premium breakout" }));
    expect(screen.getByLabelText("Reference time")).toBeTruthy();
    expect(screen.queryByRole("region", { name: "Entry rules (long)" })).toBeNull();
    fireEvent.click(screen.getByRole("tab", { name: "JSON" }));
    expect(json().dsl_schema_version).toBe("1.8");
  });

  it("lists all three templates, with the signals one marked, and loads it", async () => {
    render(<StrategyStudio />); await ready();
    expect(screen.getAllByRole("button", { name: /EMA cross|Options buy|Manual and outside signals/ })).toHaveLength(3);
    fireEvent.click(screen.getByRole("button", { name: /Manual and outside signals/ }));
    expect((screen.getByLabelText("Exit all positions at") as HTMLInputElement).value).toBe("15:15");
    expect(screen.getByText("signals")).toBeTruthy();
  });

  it("filling exit time in the form writes the value and DSL 1.3 into the JSON", async () => {
    render(<StrategyStudio />); await ready();
    fireEvent.change(screen.getByLabelText("Exit all positions at"), { target: { value: "15:10" } });
    fireEvent.click(screen.getByRole("tab", { name: "JSON" }));
    expect(json().context.exit_time).toBe("15:10");
    expect(json().dsl_schema_version).toBe("1.3");
  });

  it("choosing Forex sessions writes them and DSL 1.4 into the JSON, and says they run on a Forex pair only", async () => {
    vi.mocked(getFlowConditions).mockResolvedValue(FLOW_METRICS);
    render(<StrategyStudio orderFlow />); await ready();
    expect(screen.getByText(/These rules only run on a Forex pair/)).toBeTruthy();
    fireEvent.click(screen.getByLabelText("London"));
    fireEvent.click(screen.getByLabelText("Tokyo"));
    fireEvent.click(screen.getByRole("tab", { name: "JSON" }));
    expect(json().context.market_sessions).toEqual(["tokyo", "london"]);
    expect(json().dsl_schema_version).toBe("1.4");
  });

  it("keeps market_sessions when the form and the JSON sync, and unchecking the last one removes the key", async () => {
    render(<StrategyStudio />); await ready();
    fireEvent.click(screen.getByRole("tab", { name: "JSON" }));
    const next = { ...json(), dsl_schema_version: "1.4", context: { ...json().context, market_sessions: ["london", "new_york"] } };
    fireEvent.change(screen.getByLabelText("Strategy DSL"), { target: { value: JSON.stringify(next) } });
    fireEvent.click(screen.getByRole("tab", { name: "Form" }));
    expect((screen.getByLabelText("London") as HTMLInputElement).checked).toBe(true);
    expect((screen.getByLabelText("New York") as HTMLInputElement).checked).toBe(true);
    expect((screen.getByLabelText("Tokyo") as HTMLInputElement).checked).toBe(false);
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Renamed" } });
    fireEvent.click(screen.getByRole("tab", { name: "JSON" }));
    expect(json().context.market_sessions).toEqual(["london", "new_york"]);
    fireEvent.click(screen.getByRole("tab", { name: "Form" }));
    fireEvent.click(screen.getByLabelText("London"));
    fireEvent.click(screen.getByLabelText("New York"));
    fireEvent.click(screen.getByRole("tab", { name: "JSON" }));
    expect("market_sessions" in json().context).toBe(false);
  });

  it("Import opens a drawer; loading puts the draft in the editor, labelled and unsaved", async () => {
    const importer = { id: "rules_json", name: "Rule document", kinds: ["json"], markets: ["india", "forex"], help: "A rule document.", uses_ai: false, max_bytes: 5000, example: "" };
    vi.mocked(imp.listImporters).mockResolvedValue({ items: [importer], limits: { max_bytes: 262144 }, kinds: ["json"], markets: ["india", "forex"], reserved_ids: [] } as never);
    vi.mocked(imp.runImporter).mockResolvedValue({ importer_id: "rules_json", filename: "", valid: true, confidence: "exact", notes: ["Read it."], unmapped: [], errors: [], summary: {}, saved: false,
      dsl_json: { ...dsl, meta: { name: "From import" } } });
    render(<StrategyStudio />); await ready();
    expect(screen.queryByText("Imported draft — review before saving")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Import" }));
    await screen.findByRole("group", { name: "Importer" });
    fireEvent.change(screen.getByLabelText("Paste the source"), { target: { value: "{}" } });
    fireEvent.click(screen.getByRole("button", { name: "Run import" }));
    await screen.findByRole("region", { name: "Import result" });
    expect((screen.getByLabelText("Name") as HTMLInputElement).value).toBe("New strategy"); // nothing loaded yet
    fireEvent.click(screen.getByRole("button", { name: "Load into editor" }));
    await waitFor(() => expect((screen.getByLabelText("Name") as HTMLInputElement).value).toBe("From import"));
    expect(screen.getByText("Imported draft — review before saving")).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(api.saveVersion).not.toHaveBeenCalled();
    expect(api.createStrategy).not.toHaveBeenCalled();
  });

  it("the imported label goes away when a template is loaded", async () => {
    const importer = { id: "rules_json", name: "Rule document", kinds: ["json"], markets: ["india"], help: "", uses_ai: false, max_bytes: 5000, example: "" };
    vi.mocked(imp.listImporters).mockResolvedValue({ items: [importer], limits: { max_bytes: 1 }, kinds: ["json"], markets: ["india"], reserved_ids: [] } as never);
    vi.mocked(imp.runImporter).mockResolvedValue({ importer_id: "rules_json", filename: "", valid: true, confidence: "exact", notes: ["n"], unmapped: [], errors: [], summary: {}, saved: false, dsl_json: dsl as unknown as Record<string, unknown> });
    render(<StrategyStudio />); await ready();
    fireEvent.click(screen.getByRole("button", { name: "Import" }));
    await screen.findByRole("group", { name: "Importer" });
    fireEvent.change(screen.getByLabelText("Paste the source"), { target: { value: "{}" } });
    fireEvent.click(screen.getByRole("button", { name: "Run import" }));
    fireEvent.click(await screen.findByRole("button", { name: "Load into editor" }));
    await screen.findByText("Imported draft — review before saving");
    fireEvent.click(screen.getByRole("button", { name: /EMA cross/ }));
    expect(screen.queryByText("Imported draft — review before saving")).toBeNull();
  });

  it("edits the JSON and the form shows the change", async () => {
    render(<StrategyStudio />); await ready();
    fireEvent.click(screen.getByRole("tab", { name: "JSON" }));
    const next = { ...json(), meta: { name: "Renamed in JSON" } };
    fireEvent.change(screen.getByLabelText("Strategy DSL"), { target: { value: JSON.stringify(next) } });
    fireEvent.click(screen.getByRole("tab", { name: "Form" }));
    expect((screen.getByLabelText("Name") as HTMLInputElement).value).toBe("Renamed in JSON");
  });

  it("turns the trailing stop on and off and switches to ATR only when an ATR indicator exists", async () => {
    render(<StrategyStudio />); await ready();
    fireEvent.click(screen.getByLabelText("Trailing stop"));
    expect(screen.getByLabelText("Trail percent")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Trail percent"), { target: { value: "2.5" } });
    const atr = within(screen.getByLabelText("Trailing method")).getByRole("option", { name: "atr" }) as HTMLOptionElement;
    expect(atr.disabled).toBe(true);
    expect(screen.getByText("ATR trailing needs an ATR indicator.")).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "JSON" }));
    expect(json().risk.trailing_stop).toEqual({ enabled: true, method: "percent", value: "2.5" });
    fireEvent.click(screen.getByRole("tab", { name: "Form" }));
    fireEvent.click(screen.getByLabelText("Trailing stop"));
    fireEvent.click(screen.getByRole("tab", { name: "JSON" }));
    expect(json().risk.trailing_stop).toEqual({ enabled: false });
  });

  it("shows validator errors next to their fields and focuses a field from the list", async () => {
    vi.mocked(api.validateDsl).mockResolvedValue({ valid: false, errors: [
      { path: "context.exit_time", message: "exit_time must be later than the session start" },
      { path: "risk.stop_loss.value", message: "Value error, must be positive" },
    ] });
    render(<StrategyStudio />); await ready();
    const exit = await screen.findByText("exit_time must be later than the session start", { selector: ".ui-field-error" });
    expect(exit.id).toContain("f-context-exit-time");
    expect(screen.getByText("must be positive", { selector: ".ui-field-error" })).toBeTruthy();
    expect((screen.getByRole("button", { name: "Save version" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(await screen.findByRole("button", { name: /risk\.stop_loss\.value/ }));
    await waitFor(() => expect(document.activeElement?.id).toBe("f-risk-stop-loss-value"));
  });

  it("keeps Save disabled until a strategy is chosen, then saves a valid DSL", async () => {
    vi.mocked(api.saveVersion).mockResolvedValue({ id: "v1", strategy_id: "s1", version_int: 1, dsl_schema_version: "1.2", validated: true, created_at: "2026-11-27T04:00:00Z", dsl_json: dsl });
    render(<StrategyStudio />); await ready();
    await waitFor(() => expect(api.validateDsl).toHaveBeenCalled());
    fireEvent.click(screen.getByRole("button", { name: /EMA cross/ }));
    const save = screen.getByRole("button", { name: "Save version" }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "My strategy" }));
    await waitFor(() => expect(save.disabled).toBe(false));
    await act(async () => fireEvent.click(save));
    await waitFor(() => expect(api.saveVersion).toHaveBeenCalledWith("s1", expect.objectContaining({ meta: { name: "EMA test" } })));
  });

  it("shows a banner and disables the form when the JSON is invalid", async () => {
    render(<StrategyStudio />); await ready();
    fireEvent.click(screen.getByRole("tab", { name: "JSON" }));
    fireEvent.change(screen.getByLabelText("Strategy DSL"), { target: { value: "{ nope" } });
    expect(screen.getAllByText(/not valid JSON/).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("tab", { name: "Form" }));
    expect(screen.getByText("Form unavailable while the JSON is invalid.")).toBeTruthy();
  });

  it("adds an option selector once from the option chain hint", async () => {
    const used = vi.fn();
    render(<StrategyStudio optionHint="PE" onOptionHintUsed={used} />); await ready();
    await waitFor(() => expect(used).toHaveBeenCalledOnce());
    fireEvent.click(screen.getByRole("tab", { name: "JSON" }));
    expect(json().option).toEqual({ right: "PE", moneyness: "ATM", expiry: "CURRENT_WEEK" });
  });

  it("loads an AI draft as an unsaved, labelled draft and clears the label after saving", async () => {
    vi.mocked(ai.draftStrategy).mockResolvedValue({ valid: true, dsl_json: { ...dsl, meta: { name: "AI idea" } }, errors: [], notes: "Drafted.", attempts: 1, refused: false, saved: false,
      usage: { input_tokens: 1, output_tokens: 1, calls: 1, models: [] } });
    vi.mocked(api.saveVersion).mockResolvedValue({ id: "v1", strategy_id: "s1", version_int: 1, dsl_schema_version: "1.2", validated: true, created_at: "", dsl_json: dsl });
    render(<StrategyStudio />); await ready();
    fireEvent.click(await screen.findByRole("button", { name: "My strategy" }));
    fireEvent.click(screen.getByRole("tab", { name: "AI draft" }));
    fireEvent.change(screen.getByLabelText("Your idea"), { target: { value: "ema idea" } });
    fireEvent.click(screen.getByRole("button", { name: "Draft with AI" }));
    fireEvent.click(await screen.findByRole("button", { name: "Load into editor" }));
    expect(screen.getAllByText("AI draft — review before saving").length).toBeGreaterThan(0);
    expect(api.saveVersion).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("tab", { name: "JSON" }));
    expect(json().meta.name).toBe("AI idea");
    await waitFor(() => expect((screen.getByRole("button", { name: "Save version" }) as HTMLButtonElement).disabled).toBe(false), { timeout: 3000 });
    fireEvent.click(screen.getByRole("button", { name: "Save version" }));
    await waitFor(() => expect(api.saveVersion).toHaveBeenCalledOnce());
    await waitFor(() => expect(screen.queryByText("AI draft — review before saving")).toBeNull());
  });
});

describe("Strategies editor: building from blank", () => {
  const openJson = () => fireEvent.click(screen.getByRole("tab", { name: "JSON" }));
  const openForm = () => fireEvent.click(screen.getByRole("tab", { name: "Form" }));

  it("starts blank: no indicators, one rule each against a number to type", async () => {
    render(<StrategyStudio />); await ready();
    expect(screen.getByText(/None yet. Add one only when a rule needs it/)).toBeTruthy();
    expect(screen.getAllByText("Type a number.").length).toBe(2);
    openJson();
    expect(json().indicators).toEqual([]);
    expect(json().entry.conditions).toEqual([{ type: "compare", left: "close", op: ">", right: { const: "" } }]);
  });

  it("adds an indicator, picks it in a rule, refuses to remove it while used, and renames it with its period", async () => {
    render(<StrategyStudio />); await ready();
    fireEvent.click(within(screen.getByRole("group", { name: "Add indicator" })).getByRole("button", { name: "+ EMA" }));
    const rule = screen.getByRole("group", { name: "Entry rules (long) rule 1" });
    fireEvent.change(within(rule).getByLabelText("Condition"), { target: { value: "cross_above" } });
    fireEvent.change(within(rule).getByLabelText("Compared to"), { target: { value: "ema_20" } });
    const remove = screen.getByRole("button", { name: "Remove EMA 20" }) as HTMLButtonElement;
    expect(remove.disabled).toBe(true);
    expect(screen.getByText("Used by entry rule 1.")).toBeTruthy();
    const period = within(screen.getByRole("group", { name: "Indicator EMA 20" })).getByLabelText("Period");
    fireEvent.change(period, { target: { value: "9" } });
    fireEvent.blur(period);
    openJson();
    expect(json().indicators).toEqual([{ id: "ema_9", type: "EMA", params: { period: 9 } }]);
    expect(json().entry.conditions[0]).toEqual({ type: "crossover", left: "close", right: "ema_9", direction: "above" });
  });

  it("an unused indicator can be removed", async () => {
    render(<StrategyStudio />); await ready();
    fireEvent.click(within(screen.getByRole("group", { name: "Add indicator" })).getByRole("button", { name: "+ RSI" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove RSI 14" }));
    openJson();
    expect(json().indicators).toEqual([]);
  });

  it("Also trade short adds mirrored short rules at DSL 1.1 and removes them again", async () => {
    render(<StrategyStudio />); await ready();
    fireEvent.click(screen.getByLabelText(/Also trade short/));
    expect(screen.getByRole("region", { name: "Short entry rules" })).toBeTruthy();
    openJson();
    expect(json().dsl_schema_version).toBe("1.1");
    expect(json().short_entry?.conditions[0]).toMatchObject({ op: "<" });
    openForm();
    fireEvent.click(screen.getByLabelText(/Also trade short/));
    openJson();
    expect(json().short_entry).toBeUndefined();
  });

  it("clicking a strategy opens its latest saved version", async () => {
    vi.mocked(api.listVersions).mockResolvedValue([
      { id: "v1", strategy_id: "s1", version_int: 1, dsl_schema_version: "1.2", validated: true, created_at: "", dsl_json: dsl },
      { id: "v2", strategy_id: "s1", version_int: 2, dsl_schema_version: "1.2", validated: true, created_at: "", dsl_json: { ...dsl, meta: { name: "Second" } } },
    ]);
    render(<StrategyStudio />); await ready();
    fireEvent.click(screen.getByRole("button", { name: "My strategy" }));
    await waitFor(() => expect((screen.getByLabelText("Name") as HTMLInputElement).value).toBe("Second"));
  });
});

describe("Strategies editor: sweep values", () => {
  it("opens the sweep's strategy with the values as an unsaved draft, once", async () => {
    const used = vi.fn();
    const draft = { strategyId: "s1", label: "Sweep row 2", dsl: { ...dsl, risk: { ...dsl.risk, stop_loss: { method: "percent", value: "2" } } } };
    const { rerender } = render(<StrategyStudio />); await ready();
    rerender(<StrategyStudio sweepDraft={draft} onSweepDraftUsed={used} />);
    await screen.findByText("Sweep values — review before saving");
    fireEvent.click(screen.getByRole("tab", { name: "JSON" }));
    expect(json().risk.stop_loss?.value).toBe("2");
    expect(used).toHaveBeenCalledTimes(1);
    expect(api.saveVersion).not.toHaveBeenCalled();
    expect(screen.getByText("Sweep row 2 loaded. It is not saved; review it, then Save version.")).toBeTruthy();
    const selected = screen.getByRole("button", { name: /My strategy/ });
    expect(selected.getAttribute("aria-pressed")).toBe("true");
  });
});

describe("Strategies editor: partial exits and option legs (rule document 1.5)", () => {
  const openJson = () => fireEvent.click(screen.getByRole("tab", { name: "JSON" }));

  it("a preset fills the legs, sets DSL 1.5, marks it backtest only and disables what legs refuse", async () => {
    render(<StrategyStudio />); await ready();
    const presets = screen.getByRole("group", { name: "Option leg presets" });
    fireEvent.click(within(presets).getByRole("button", { name: "Iron condor" }));
    expect(screen.getAllByRole("group", { name: /^Leg \d$/ })).toHaveLength(4);
    expect(screen.getByText("Backtest only")).toBeTruthy();
    expect((screen.getByLabelText("Trailing stop") as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByLabelText("Partial exits") as HTMLInputElement).disabled).toBe(true);
    expect(screen.getByText("Not available with option legs.")).toBeTruthy();
    const stop = within(screen.getByLabelText("Stop loss")).getAllByRole("option").map((o) => o.textContent);
    expect(stop).toEqual(["percent of net premium", "points of net premium"]);
    expect(screen.getByText(/Of the net premium \(a percent stop may go up to 1000\)/)).toBeTruthy();
    openJson();
    expect(json().dsl_schema_version).toBe("1.5");
    expect(json().options).toHaveLength(4);
    expect(json().option).toBeUndefined();
  });

  it("edits a leg, adds up to four, and removing the legs returns to a lower version", async () => {
    render(<StrategyStudio />); await ready();
    fireEvent.click(within(screen.getByRole("group", { name: "Option leg presets" })).getByRole("button", { name: "Vertical spread" }));
    const second = screen.getByRole("group", { name: "Leg 2" });
    fireEvent.change(within(second).getByLabelText("Moneyness"), { target: { value: "ATM+3" } });
    fireEvent.change(within(second).getByLabelText("Ratio"), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "Add leg" }));
    fireEvent.click(screen.getByRole("button", { name: "Add leg" }));
    expect((screen.getByRole("button", { name: "Add leg" }) as HTMLButtonElement).disabled).toBe(true);
    openJson();
    expect(json().options?.[1]).toMatchObject({ moneyness: "ATM+3", ratio: 2 });
    fireEvent.click(screen.getByRole("tab", { name: "Form" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove option legs" }));
    openJson();
    expect(json().options).toBeUndefined();
    expect(json().dsl_schema_version).toBe("1.4");
  });

  it("partial exits: adds steps, shows what stays for the target and stop, and writes 1.5", async () => {
    render(<StrategyStudio />); await ready();
    fireEvent.click(screen.getByLabelText("Partial exits"));
    const step1 = screen.getByRole("group", { name: "Partial exit 1" });
    expect(within(step1).getByLabelText("Close %")).toBeTruthy();
    expect(screen.getByText("50 % stays for the target / stop")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Add step" }));
    expect(screen.getByText("25 % stays for the target / stop")).toBeTruthy();
    fireEvent.change(within(screen.getByRole("group", { name: "Partial exit 2" })).getByLabelText("Close %"), { target: { value: "50" } });
    expect(screen.getByText("The shares must add up to less than 100 %.")).toBeTruthy();
    fireEvent.click(screen.getByLabelText("Move the stop to the entry after the first step"));
    expect(screen.getByText(/Backtest only: a strategy with partial exits or option legs cannot be deployed to paper/)).toBeTruthy();
    openJson();
    expect(json().dsl_schema_version).toBe("1.5");
    expect(json().risk.partial_exits).toEqual({
      steps: [{ method: "rr", value: "1", close_percent: "50" }, { method: "rr", value: "2", close_percent: "50" }], move_stop_to_entry: true,
    });
  });

  it("limits partial-exit methods: ATR is off without an ATR indicator", async () => {
    render(<StrategyStudio />); await ready();
    fireEvent.click(screen.getByLabelText("Partial exits"));
    const level = within(screen.getByRole("group", { name: "Partial exit 1" })).getByLabelText("Level") as HTMLSelectElement;
    const atr = Array.from(level.options).find((o) => o.value === "atr");
    expect(atr?.disabled).toBe(true);
  });

  it("shows each validator message at its field, by the paths the API names", async () => {
    vi.mocked(api.validateDsl).mockResolvedValue({ valid: false, errors: [
      { path: "risk.partial_exits.steps[0].close_percent", message: "must be above 0 and below 100" },
      { path: "options[1].moneyness", message: "not a moneyness" },
      { path: "options", message: "legs must share one expiry" },
    ] });
    render(<StrategyStudio />); await ready();
    fireEvent.click(screen.getByLabelText("Partial exits"));
    expect(await screen.findByText("must be above 0 and below 100", { selector: ".ui-field-error" })).toBeTruthy();
    fireEvent.click(within(screen.getByRole("group", { name: "Option leg presets" })).getByRole("button", { name: "Straddle" }));
    expect(await screen.findByText("not a moneyness", { selector: ".ui-field-error" })).toBeTruthy();
    expect(screen.getAllByText("legs must share one expiry", { selector: ".ui-field-error" }).length).toBeGreaterThanOrEqual(1);
  });

  it("opens a saved version, which the API returns with absent blocks as null, without crashing", async () => {
    const saved = { ...dsl, option: null, options: null, short_entry: null, short_exit: null, risk: { ...dsl.risk, partial_exits: null, max_daily_loss: null } } as unknown as StrategyDsl;
    vi.mocked(api.listVersions).mockResolvedValue([{ id: "v1", strategy_id: "s1", version_int: 1, dsl_schema_version: "1.2", validated: true, created_at: "2026-11-27T04:00:00Z", dsl_json: saved }]);
    render(<StrategyStudio />); await ready();
    fireEvent.click(screen.getByRole("button", { name: "My strategy" }));
    fireEvent.click(await screen.findByRole("tab", { name: "Versions" }));
    fireEvent.click(await screen.findByRole("button", { name: "v1" }));
    await screen.findByText(/Opened v1/);
    expect(screen.getByRole("button", { name: "Trade options (add selector)" })).toBeTruthy();
    expect(screen.queryByText(/Short rules are not allowed/)).toBeNull();
    expect((screen.getByLabelText("Partial exits") as HTMLInputElement).checked).toBe(false);
    fireEvent.click(within(screen.getByRole("group", { name: "Option leg presets" })).getByRole("button", { name: "Straddle" }));
    expect(screen.getAllByRole("group", { name: /^Leg \d$/ })).toHaveLength(2);
    expect(screen.queryByText(/Short rules are not allowed/)).toBeNull();
  });

  it("opens a saved 1.5 version with option legs and partial exits in the form", async () => {
    const saved = { ...dsl, dsl_schema_version: "1.5", option: null, short_entry: null, short_exit: null, options: [
      { action: "SELL", right: "CE", moneyness: "ATM+1", expiry: "CURRENT_WEEK", ratio: 1 }, { action: "BUY", right: "CE", moneyness: "ATM+3", expiry: "CURRENT_WEEK", ratio: 1 }],
      risk: { ...dsl.risk, stop_loss: { method: "percent", value: "40" } } } as unknown as StrategyDsl;
    vi.mocked(api.listVersions).mockResolvedValue([{ id: "v1", strategy_id: "s1", version_int: 1, dsl_schema_version: "1.5", validated: true, created_at: "2026-11-27T04:00:00Z", dsl_json: saved }]);
    render(<StrategyStudio />); await ready();
    fireEvent.click(screen.getByRole("button", { name: "My strategy" }));
    fireEvent.click(await screen.findByRole("tab", { name: "Versions" }));
    fireEvent.click(await screen.findByRole("button", { name: "v1" }));
    await screen.findByText(/Opened v1/);
    expect(screen.getAllByRole("group", { name: /^Leg \d$/ })).toHaveLength(2);
    expect((within(screen.getByRole("group", { name: "Leg 1" })).getByLabelText("Action") as HTMLSelectElement).value).toBe("SELL");
    expect(screen.getByText("Backtest only")).toBeTruthy();
  });

  it("offers order-flow rules on the Forex side, sends a saved version to the check and never to a backtest", async () => {
    vi.mocked(getFlowConditions).mockResolvedValue(FLOW_METRICS);
    const check = vi.fn();
    vi.mocked(api.listVersions).mockResolvedValue([{ id: "v1", version_int: 1, created_at: "2026-12-25T10:00:00Z", dsl_json: { ...dsl, dsl_schema_version: "1.7", entry: { type: "group", op: "AND", conditions: [{ type: "orderflow", metric: "delta", params: {}, op: ">", value: "1" }] } } }] as never);
    render(<StrategyStudio orderFlow onCheckOrderFlow={check} onOpenBacktests={vi.fn()} />); await ready();
    expect(await screen.findAllByRole("button", { name: "Add order-flow rule" })).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "My strategy" }));
    await screen.findByText("OrderFlow only");
    expect((screen.getByRole("button", { name: "Backtest this version" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Check on order flow" }));
    expect(check).toHaveBeenCalledWith({ strategyId: "s1", versionId: "v1" });
  });

  it("brings the builder into view from the button, for a phone where it sits below the list", async () => {
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    render(<StrategyStudio />); await ready();
    fireEvent.click(screen.getByRole("button", { name: "Guided builder" }));
    expect(screen.getByRole("tab", { name: "Guided" }).getAttribute("aria-selected")).toBe("true");
    expect(scroll).toHaveBeenCalledWith({ block: "start" });
  });

  it("lists on each side only its own strategies and templates", async () => {
    vi.mocked(api.listStrategies).mockResolvedValue([
      { id: "o", name: "Option one", description: "", created_at: "", markets: ["india"] },
      { id: "f", name: "Euro one", description: "", created_at: "", markets: ["forex"] },
      { id: "b", name: "Anywhere", description: "", created_at: "", markets: ["india", "forex"] }]);
    vi.mocked(api.listTemplates).mockResolvedValue(templates.map((t) => ({ ...t, markets: ["india"] })));
    vi.mocked(getFlowConditions).mockResolvedValue(FLOW_METRICS);
    const forex = render(<StrategyStudio orderFlow />); await ready();
    expect(screen.queryByRole("button", { name: "Option one" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Options buy" })).toBeNull();
    for (const name of ["Euro one", "Anywhere", "Blank strategy"]) expect(screen.getByRole("button", { name })).toBeTruthy();
    forex.unmount();
    render(<StrategyStudio />); await ready();
    expect(screen.queryByRole("button", { name: "Euro one" })).toBeNull();
    for (const name of ["Option one", "Anywhere", "Options buy"]) expect(screen.getByRole("button", { name })).toBeTruthy();
  });

  it("leaves options and partial exits out of the form on Forex, and Forex sessions out on the Indian side", async () => {
    vi.mocked(getFlowConditions).mockResolvedValue(FLOW_METRICS);
    const forex = render(<StrategyStudio orderFlow />); await ready();
    expect(screen.queryByRole("region", { name: "Option selector" })).toBeNull();
    expect(within(screen.getByRole("region", { name: "Strategy editor" })).queryByText(/\b(options?|futures|premium)\b/i)).toBeNull();
    expect(screen.queryByLabelText("Partial exits")).toBeNull();
    expect(screen.getByLabelText("London")).toBeTruthy();
    forex.unmount();
    render(<StrategyStudio />); await ready();
    expect(screen.queryByLabelText("London")).toBeNull();
    expect(screen.getByRole("region", { name: "Option selector" })).toBeTruthy();
  });

  it("says so when an option document is opened on the Forex side, and lets the option part be removed", async () => {
    vi.mocked(getFlowConditions).mockResolvedValue(FLOW_METRICS);
    vi.mocked(api.listVersions).mockResolvedValue([{ id: "v1", version_int: 1, created_at: "2026-12-25T10:00:00Z", dsl_json: { ...dsl, option: { underlying: "SPOT", right: "CE", moneyness: "ATM", expiry: "CURRENT_WEEK" } } }] as never);
    render(<StrategyStudio orderFlow />); await ready();
    fireEvent.click(screen.getByRole("button", { name: "My strategy" }));
    expect(await screen.findByText(/a Forex pair cannot run it/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Remove option selector" }));
    expect(screen.queryByText(/a Forex pair cannot run it/)).toBeNull();
  });

  it("does not offer or ask for order flow on the Indian side", async () => {
    render(<StrategyStudio />); await ready();
    expect(screen.queryByRole("button", { name: "Add order-flow rule" })).toBeNull();
    expect(getFlowConditions).not.toHaveBeenCalled();
  });
});
