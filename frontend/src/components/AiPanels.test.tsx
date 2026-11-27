// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as ai from "../api/ai";
import { ApiError } from "../api/client";
import type { AiConnection, AiProviders, AiUsage } from "../api/ai";
import { AiDraftPanel } from "./AiDraftPanel";
import { AiSettings } from "./AiSettings";
import { ExplainPanel } from "./ExplainPanel";

vi.mock("../api/ai", () => ({
  listAiProviders: vi.fn(), listAiConnections: vi.fn(), getAiUsage: vi.fn(), createAiConnection: vi.fn(), updateAiConnection: vi.fn(),
  deleteAiConnection: vi.fn(), draftStrategy: vi.fn(), explainBacktest: vi.fn(),
}));

const providers: AiProviders = {
  use_cases: ["strategy_draft", "explain_backtest"], default_monthly_token_budget: 500000,
  items: [{ id: "anthropic", name: "Anthropic", default_model: "m-default", docs_url: null, notes: "", models: [{ id: "m-fast", label: "Fast", tier: "cheap" }],
    fields: [{ name: "api_key", label: "API key", secret: true, required: true, help: "", choices: null }] }],
};
const connection: AiConnection = { id: "c1", provider_id: "anthropic", provider_name: "Anthropic", label: "Main", config: { monthly_token_budget: 500000, model_strategy_draft: "m-fast" },
  secrets_set: ["api_key"], secrets_readable: true, is_default: true, created_at: "" };
const usage: AiUsage = { month_start: "", input_tokens: 1000, output_tokens: 1500, calls: 3, used_tokens: 2500, budget_tokens: 500000, remaining_tokens: 497500, configured: true };
const callUsage = { input_tokens: 1200, output_tokens: 300, calls: 1, models: ["m-fast"] };

beforeEach(() => {
  vi.mocked(ai.listAiProviders).mockResolvedValue(providers);
  vi.mocked(ai.listAiConnections).mockResolvedValue({ items: [connection] });
  vi.mocked(ai.getAiUsage).mockResolvedValue(usage);
});
afterEach(() => { cleanup(); vi.resetAllMocks(); });

describe("Settings → AI", () => {
  it("shows usage, the connection with models, and never a key", async () => {
    render(<AiSettings />);
    expect(await screen.findByText("Main")).toBeTruthy();
    expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBe("0");
    expect(screen.getByText(/2,500 of 500,000 tokens used this month/)).toBeTruthy();
    expect(screen.getByText("Default")).toBeTruthy();
    expect(screen.getByText("m-fast")).toBeTruthy();
    expect(screen.getByText("m-default")).toBeTruthy();
    expect(screen.getByText("Saved keys: api_key.")).toBeTruthy();
  });

  it("opens the edit form with a blank key and saves without sending it", async () => {
    vi.mocked(ai.updateAiConnection).mockResolvedValue(connection);
    render(<AiSettings />);
    await screen.findByText("Main");
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    const form = await screen.findByRole("form", { name: "AI provider" });
    expect(within(form).getByText(/saved/)).toBeTruthy();
    expect((within(form).getByLabelText(/API key/) as HTMLInputElement).value).toBe("");
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(ai.updateAiConnection).toHaveBeenCalledOnce());
    const [id, body] = vi.mocked(ai.updateAiConnection).mock.calls[0]!;
    expect(id).toBe("c1");
    expect(body).not.toHaveProperty("secrets");
    expect(body.config).toMatchObject({ monthly_token_budget: 500000, model_strategy_draft: "m-fast" });
  });

  it("adds a provider only with a label and a key", async () => {
    vi.mocked(ai.listAiConnections).mockResolvedValue({ items: [] });
    vi.mocked(ai.createAiConnection).mockResolvedValue(connection);
    render(<AiSettings />);
    expect(await screen.findByText(/No AI provider yet/)).toBeTruthy();
    fireEvent.click(screen.getAllByRole("button", { name: "Add AI provider" })[0]!);
    const form = await screen.findByRole("form", { name: "AI provider" });
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    expect(await within(form).findByText("API key is required.")).toBeTruthy();
    expect(ai.createAiConnection).not.toHaveBeenCalled();
    fireEvent.change(within(form).getByLabelText("Label"), { target: { value: "Mine" } });
    fireEvent.change(within(form).getByLabelText(/API key/), { target: { value: "sk-test" } });
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(ai.createAiConnection).toHaveBeenCalledWith({ provider_id: "anthropic", label: "Mine", secrets: { api_key: "sk-test" }, config: { monthly_token_budget: 500000 } }));
  });

  it("confirms before deleting, and shows an error with Retry", async () => {
    vi.mocked(ai.deleteAiConnection).mockResolvedValue(null);
    render(<AiSettings />);
    await screen.findByText("Main");
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancel" }));
    expect(ai.deleteAiConnection).not.toHaveBeenCalled();
    cleanup();
    vi.mocked(ai.getAiUsage).mockRejectedValueOnce(new Error("usage down"));
    render(<AiSettings />);
    expect(await screen.findByText("usage down")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Main")).toBeTruthy();
  });
});

describe("Draft with AI", () => {
  const draft = { valid: true, dsl_json: { meta: { name: "AI" } }, errors: [], notes: "Uses EMA.\n\nStop at 1%.", attempts: 1, refused: false, saved: false as const, usage: callUsage };

  it("drafts with a mocked response, labels it, and loads it only on request", async () => {
    vi.mocked(ai.draftStrategy).mockResolvedValue(draft);
    const onLoad = vi.fn();
    render(<AiDraftPanel onLoad={onLoad} />);
    const draftButton = screen.getByRole("button", { name: "Draft with AI" }) as HTMLButtonElement;
    expect(draftButton.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Your idea"), { target: { value: "Buy when EMA crosses" } });
    fireEvent.change(screen.getByLabelText("Segment"), { target: { value: "IDX" } });
    fireEvent.click(draftButton);
    expect(await screen.findByText("AI draft — review before saving")).toBeTruthy();
    expect(ai.draftStrategy).toHaveBeenCalledWith({ idea: "Buy when EMA crosses", segment: "IDX" });
    expect(screen.getByText("Stop at 1%.")).toBeTruthy();
    expect(screen.getByText(/This call used 1,200 input and 300 output tokens/)).toBeTruthy();
    expect(onLoad).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Load into editor" }));
    expect(onLoad).toHaveBeenCalledWith({ meta: { name: "AI" } });
  });

  it("shows a busy state while drafting", async () => {
    let finish: (v: typeof draft) => void = () => undefined;
    vi.mocked(ai.draftStrategy).mockReturnValue(new Promise((resolve) => { finish = resolve; }));
    render(<AiDraftPanel onLoad={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Your idea"), { target: { value: "idea" } });
    fireEvent.click(screen.getByRole("button", { name: "Draft with AI" }));
    const busy = await screen.findByRole("button", { name: /Drafting\.\.\. this can take a minute/ });
    expect((busy as HTMLButtonElement).disabled).toBe(true);
    finish(draft);
    expect(await screen.findByText("AI draft — review before saving")).toBeTruthy();
  });

  it("lists validator errors for an invalid draft and says so when the provider refused", async () => {
    vi.mocked(ai.draftStrategy).mockResolvedValueOnce({ ...draft, valid: false, errors: [{ path: "risk.stop_loss", message: "required" }], attempts: 3 });
    render(<AiDraftPanel onLoad={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Your idea"), { target: { value: "idea" } });
    fireEvent.click(screen.getByRole("button", { name: "Draft with AI" }));
    const issues = await screen.findByRole("list", { name: "Draft issues" });
    expect(within(issues).getByText("risk.stop_loss")).toBeTruthy();
    expect(screen.getByText(/after 3 attempts/)).toBeTruthy();
    vi.mocked(ai.draftStrategy).mockResolvedValueOnce({ ...draft, refused: true, dsl_json: null });
    fireEvent.click(screen.getByRole("button", { name: "Draft with AI" }));
    expect(await screen.findByText(/declined this request, so nothing was drafted/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Load into editor" })).toBeNull();
  });

  it("links to Settings → AI when no provider is set up, and offers a retry for a retryable provider error", async () => {
    const open = vi.fn();
    vi.mocked(ai.draftStrategy).mockRejectedValueOnce(new ApiError(409, "AI_NOT_CONFIGURED", "none"));
    render(<AiDraftPanel onLoad={vi.fn()} onOpenAiSettings={open} />);
    fireEvent.change(screen.getByLabelText("Your idea"), { target: { value: "idea" } });
    fireEvent.click(screen.getByRole("button", { name: "Draft with AI" }));
    fireEvent.click(await screen.findByRole("button", { name: "Open Settings → AI" }));
    expect(open).toHaveBeenCalledOnce();
    vi.mocked(ai.draftStrategy).mockRejectedValueOnce(new ApiError(502, "AI_PROVIDER_ERROR", "Provider busy", { retryable: true }));
    fireEvent.click(screen.getByRole("button", { name: "Draft with AI" }));
    expect(await screen.findByRole("button", { name: "Try again" })).toBeTruthy();
  });
});

describe("Explain", () => {
  const result = { run_id: "r1", text: "Net P&L was positive.\n\nDrawdown was small.", refused: false, truncated: false, unverified_numbers: ["12.5%"], trades_omitted: 4, usage: callUsage };

  it("renders paragraphs, the unverified warning, omitted trades and usage, with the question sent", async () => {
    vi.mocked(ai.explainBacktest).mockResolvedValue(result);
    render(<ExplainPanel runId="r1" />);
    fireEvent.change(screen.getByLabelText("Question (optional)"), { target: { value: " why? " } });
    fireEvent.click(screen.getByRole("button", { name: "Explain" }));
    expect(await screen.findByText("AI commentary")).toBeTruthy();
    expect(ai.explainBacktest).toHaveBeenCalledWith("r1", "why?");
    expect(screen.getByText("Drawdown was small.")).toBeTruthy();
    expect(screen.getByText("These figures are not in the stored result: 12.5%")).toBeTruthy();
    expect(screen.getByText(/did not see 4 trades/)).toBeTruthy();
    expect(screen.getByText(/1,200 input and 300 output/)).toBeTruthy();
  });

  it("shows no warning when every figure is verified, and handles a refusal and a missing provider", async () => {
    vi.mocked(ai.explainBacktest).mockResolvedValueOnce({ ...result, unverified_numbers: [], trades_omitted: 0 });
    render(<ExplainPanel runId="r1" />);
    fireEvent.click(screen.getByRole("button", { name: "Explain" }));
    await screen.findByText("AI commentary");
    expect(screen.queryByText(/not in the stored result/)).toBeNull();
    expect(screen.queryByText(/did not see/)).toBeNull();
    vi.mocked(ai.explainBacktest).mockResolvedValueOnce({ ...result, refused: true });
    fireEvent.click(screen.getByRole("button", { name: "Explain" }));
    expect(await screen.findByText(/declined this request/)).toBeTruthy();
    vi.mocked(ai.explainBacktest).mockRejectedValueOnce(new ApiError(409, "AI_NOT_CONFIGURED", "none"));
    fireEvent.click(screen.getByRole("button", { name: "Explain" }));
    expect(await screen.findByText("No AI provider is set up yet.")).toBeTruthy();
  });
});
