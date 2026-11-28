// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import * as api from "../api/strategyImport";
import type { ImportResult, ImporterInfo } from "../api/strategyImport";
import { StrategyImportDrawer } from "./StrategyImportDrawer";

vi.mock("../api/strategyImport", () => ({ listImporters: vi.fn(), runImporter: vi.fn() }));

const rules: ImporterInfo = { id: "rules_json", name: "Rule document", kinds: ["json"], markets: ["india", "forex"], help: "A rule document of this platform.", uses_ai: false, max_bytes: 2000, example: '{"dsl_schema_version":"1.3"}' };
const signals: ImporterInfo = { id: "signal_list", name: "Signal list", kinds: ["csv"], markets: ["india", "forex"], help: "A CSV of timestamped signals.", uses_ai: false, max_bytes: 2000, example: "timestamp,action" };
const ai: ImporterInfo = { id: "bot_text", name: "Bot description", kinds: ["json", "text"], markets: ["india"], help: "Plain text.", uses_ai: true, max_bytes: 2000, example: "" };
const list = (items: ImporterInfo[]) => ({ items, limits: { max_bytes: 262144 }, kinds: ["json", "csv", "text"] as api.ImportKind[], markets: ["india", "forex"] as api.ImportMarket[], reserved_ids: [] });

const dsl = { dsl_schema_version: "1.3", meta: { name: "Imported" } };
const result = (over: Partial<ImportResult> = {}): ImportResult => ({
  importer_id: "rules_json", filename: "", valid: true, dsl_json: dsl, errors: [], notes: ["Read a rule document of schema 1.3."], unmapped: [], confidence: "exact", summary: {}, saved: false, ...over,
});

beforeEach(() => vi.mocked(api.listImporters).mockResolvedValue(list([rules, signals, ai])));
afterEach(() => { cleanup(); vi.resetAllMocks(); });

async function open(onLoad = vi.fn(), onClose = vi.fn()) {
  render(<StrategyImportDrawer open onClose={onClose} onLoad={onLoad} />);
  await screen.findByRole("group", { name: "Importer" });
  return { onLoad, onClose };
}
const paste = (text: string) => fireEvent.change(screen.getByLabelText("Paste the source"), { target: { value: text } });
const run = () => fireEvent.click(screen.getByRole("button", { name: "Run import" }));
const card = (name: RegExp) => within(screen.getByRole("group", { name: "Importer" })).getByRole("button", { name });

describe("Import drawer: loading the importers", () => {
  it("shows a loading line, then one card per importer from the API with an AI chip", async () => {
    let finish: (v: ReturnType<typeof list>) => void = () => undefined;
    vi.mocked(api.listImporters).mockReturnValue(new Promise((r) => { finish = r; }));
    render(<StrategyImportDrawer open onClose={vi.fn()} onLoad={vi.fn()} />);
    expect(screen.getByText("Loading importers...")).toBeTruthy();
    finish(list([rules, signals, ai]));
    await screen.findByRole("group", { name: "Importer" });
    expect(screen.getAllByRole("button", { name: /Rule document|Signal list|Bot description/ })).toHaveLength(3);
    expect(within(card(/Bot description/)).getByText("AI")).toBeTruthy();
    expect(card(/Rule document/).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByText(/It is never run, and it is not stored\./)).toBeTruthy();
  });

  it("shows the error with a Retry", async () => {
    vi.mocked(api.listImporters).mockRejectedValueOnce(new ApiError(500, "HTTP_ERROR", "Importers are unavailable."));
    render(<StrategyImportDrawer open onClose={vi.fn()} onLoad={vi.fn()} />);
    expect(await screen.findByText("Importers are unavailable.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await screen.findByRole("group", { name: "Importer" });
  });

  it("says so when the list is empty", async () => {
    vi.mocked(api.listImporters).mockResolvedValue(list([]));
    render(<StrategyImportDrawer open onClose={vi.fn()} onLoad={vi.fn()} />);
    expect(await screen.findByText("No importers are available.")).toBeTruthy();
  });
});

describe("Import drawer: the source", () => {
  it("offers the market and content type only when the importer has a choice, and shows its example", async () => {
    await open();
    expect(screen.getByLabelText("Market")).toBeTruthy();
    expect(screen.queryByLabelText("Content type")).toBeNull();
    expect((screen.getByLabelText("Paste the source") as HTMLTextAreaElement).placeholder).toBe(rules.example);
    fireEvent.click(card(/Bot description/));
    expect(screen.queryByLabelText("Market")).toBeNull();
    expect(screen.getByLabelText("Content type")).toBeTruthy();
  });

  it("keeps Run import off until there is text, and sends the kind, market and text", async () => {
    vi.mocked(api.runImporter).mockResolvedValue(result());
    await open();
    expect((screen.getByRole("button", { name: "Run import" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Market"), { target: { value: "forex" } });
    paste('{"a":1}');
    run();
    await screen.findByRole("region", { name: "Import result" });
    expect(api.runImporter).toHaveBeenCalledWith("rules_json", { kind: "json", content: '{"a":1}', market: "forex" });
  });

  it("blocks pasted text over the importer's limit before sending", async () => {
    await open();
    paste("x".repeat(2001));
    expect(screen.getByText("This is over the limit of 2 KB.")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Run import" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("limits the picker to the kind, reads a good file as text and sends its name", async () => {
    vi.mocked(api.runImporter).mockResolvedValue(result({ importer_id: "signal_list" }));
    await open();
    fireEvent.click(card(/Signal list/));
    const input = screen.getByLabelText("Or choose a file") as HTMLInputElement;
    expect(input.accept).toContain(".csv");
    const file = new File(["timestamp,action\n2026-11-02T09:20:00+05:30,ENTER_LONG\n"], "signals.csv", { type: "text/csv" });
    fireEvent.change(input, { target: { files: [file] } });
    await screen.findByText("Read signals.csv");
    expect((screen.getByLabelText("Paste the source") as HTMLTextAreaElement).value).toContain("ENTER_LONG");
    run();
    await waitFor(() => expect(api.runImporter).toHaveBeenCalledWith("signal_list", expect.objectContaining({ kind: "csv", filename: "signals.csv", market: "india" })));
  });

  it("refuses a file that is too big or the wrong type, and does not read it", async () => {
    await open();
    fireEvent.click(card(/Signal list/));
    const input = screen.getByLabelText("Or choose a file");
    fireEvent.change(input, { target: { files: [new File(["x".repeat(3000)], "big.csv")] } });
    expect((await screen.findByRole("alert")).textContent).toBe("This file is 3 KB; the limit is 2 KB.");
    fireEvent.change(input, { target: { files: [new File(["{}"], "rules.json")] } });
    expect((await screen.findByRole("alert")).textContent).toBe("Choose a .csv file for CSV content.");
    expect((screen.getByLabelText("Paste the source") as HTMLTextAreaElement).value).toBe("");
  });
});

describe("Import drawer: the result", () => {
  it("shows an exact copy with its notes and a Load into editor that only fires when pressed", async () => {
    vi.mocked(api.runImporter).mockResolvedValue(result());
    const { onLoad, onClose } = await open();
    paste("{}");
    run();
    const review = await screen.findByRole("region", { name: "Import result" });
    expect(within(review).getByText("Exact copy")).toBeTruthy();
    expect(within(review).getByText("Valid draft")).toBeTruthy();
    expect(within(screen.getByRole("list", { name: "What was understood" })).getByText("Read a rule document of schema 1.3.")).toBeTruthy();
    expect(within(review).getByText("Nothing is saved. The draft opens in the editor for you to review.")).toBeTruthy();
    expect(onLoad).not.toHaveBeenCalled();
    fireEvent.click(within(review).getByRole("button", { name: "Load into editor" }));
    expect(onLoad).toHaveBeenCalledWith(dsl);
    expect(onClose).toHaveBeenCalled();
  });

  it("always shows what was not carried over, and a summary table for a signal list", async () => {
    vi.mocked(api.runImporter).mockResolvedValue(result({
      importer_id: "signal_list", confidence: "low", notes: ["Rules cannot be read from signals."],
      unmapped: ["The signals themselves are not imported.", "Column broker_note was ignored."],
      summary: { rows: 3, signals: 3, by_action: { ENTER_LONG: 2, EXIT: 1 }, sessions: { timezone: "IST", entries_outside_nse_hours: 0 } },
    }));
    await open();
    fireEvent.click(card(/Signal list/));
    paste("timestamp,action");
    run();
    const review = await screen.findByRole("region", { name: "Import result" });
    expect(within(review).getByText("Low — rules not known")).toBeTruthy();
    expect(within(review).getByText("Not carried into the draft")).toBeTruthy();
    expect(within(screen.getByRole("list", { name: "Not carried into the draft" })).getAllByRole("listitem")).toHaveLength(2);
    const table = within(screen.getByRole("region", { name: "Source summary" }));
    expect(table.getByText("Rows read")).toBeTruthy();
    expect(table.getByText("Enter long 2 · Exit 1")).toBeTruthy();
    expect(table.getByText("Timezone IST · Entries outside nse hours 0")).toBeTruthy();
  });

  it("shows validation errors with their paths and still allows loading the draft", async () => {
    vi.mocked(api.runImporter).mockResolvedValue(result({ valid: false, confidence: "exact", errors: [{ path: "risk.stop_loss.value", message: "must be greater than 0" }] }));
    const { onLoad } = await open();
    paste("{}");
    run();
    const review = await screen.findByRole("region", { name: "Import result" });
    expect(within(review).getByText("Draft has issues")).toBeTruthy();
    const problems = within(screen.getByRole("list", { name: "Import problems" }));
    expect(problems.getByText("risk.stop_loss.value")).toBeTruthy();
    expect(problems.getByText(/must be greater than 0/)).toBeTruthy();
    fireEvent.click(within(review).getByRole("button", { name: "Load into editor" }));
    expect(onLoad).toHaveBeenCalledWith(dsl);
  });

  it("says there is no draft, shows the errors, and keeps Load into editor off", async () => {
    vi.mocked(api.runImporter).mockResolvedValue(result({ dsl_json: null, valid: false, confidence: "none", notes: ["The text is not JSON."], errors: [{ path: "", message: "Expecting value at line 1" }] }));
    await open();
    paste("nope");
    run();
    const review = await screen.findByRole("region", { name: "Import result" });
    expect(within(review).getByText("No draft")).toBeTruthy();
    expect(within(review).getByText("Nothing usable was found in the source, so there is no draft.")).toBeTruthy();
    expect(within(review).getByText("Expecting value at line 1")).toBeTruthy();
    expect((within(review).getByRole("button", { name: "Load into editor" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("shows the server's refusal exactly as sent and no result", async () => {
    vi.mocked(api.runImporter).mockRejectedValue(new ApiError(422, "VALIDATION_ERROR", "The content is larger than 2048 bytes.", { reason: "too_large", limit_bytes: 2048 }));
    await open();
    paste("{}");
    run();
    expect(await screen.findByText("The content is larger than 2048 bytes.")).toBeTruthy();
    expect(screen.queryByRole("region", { name: "Import result" })).toBeNull();
  });

  it("clears an earlier result when another importer is chosen", async () => {
    vi.mocked(api.runImporter).mockResolvedValue(result());
    await open();
    paste("{}");
    run();
    await screen.findByRole("region", { name: "Import result" });
    fireEvent.click(card(/Signal list/));
    expect(screen.queryByRole("region", { name: "Import result" })).toBeNull();
  });
});
