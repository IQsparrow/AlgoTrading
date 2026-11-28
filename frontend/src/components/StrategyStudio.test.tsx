// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { StrategyDsl, StrategyTemplate } from "../api/types";
import * as api from "../api/strategies";
import * as ai from "../api/ai";
import * as imp from "../api/strategyImport";
import { StrategyStudio } from "./StrategyStudio";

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
async function ready() { await screen.findByText("New from template"); await waitFor(() => expect(screen.getByLabelText("Name")).toBeTruthy()); }

beforeEach(() => {
  vi.mocked(api.listTemplates).mockResolvedValue(templates);
  vi.mocked(api.listStrategies).mockResolvedValue([{ id: "s1", name: "My strategy", description: "", created_at: "" }]);
  vi.mocked(api.listVersions).mockResolvedValue([]);
  vi.mocked(api.validateDsl).mockResolvedValue({ valid: true, errors: [] });
});
afterEach(() => { cleanup(); vi.resetAllMocks(); });

describe("Strategies editor", () => {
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
    render(<StrategyStudio />); await ready();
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
    expect((screen.getByLabelText("Name") as HTMLInputElement).value).toBe("EMA test"); // nothing loaded yet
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
