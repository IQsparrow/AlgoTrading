import { describe, expect, it } from "vitest";
import { ApiError } from "../api/client";
import type { AiProvider } from "../api/ai";
import { aiBody, aiError, aiFormProblems, callUsageLine, omittedLine, paragraphs, unverifiedWarning, usageShare, usageSummary } from "./ai";

const provider: AiProvider = {
  id: "anthropic", name: "Anthropic", default_model: "m-default", docs_url: null, notes: "",
  models: [{ id: "m-fast", label: "Fast", tier: "cheap" }],
  fields: [{ name: "api_key", label: "API key", secret: true, required: true, help: "", choices: null }, { name: "region", label: "Region", secret: false, required: false, help: "", choices: null }],
};

describe("aiError", () => {
  it("maps the three AI error codes", () => {
    expect(aiError(new ApiError(409, "AI_NOT_CONFIGURED", "x"))).toMatchObject({ notConfigured: true, tone: "warn" });
    expect(aiError(new ApiError(409, "AI_BUDGET_EXCEEDED", "x"))).toMatchObject({ notConfigured: false, tone: "warn" });
    expect(aiError(new ApiError(502, "AI_PROVIDER_ERROR", "Provider busy", { retryable: true }))).toMatchObject({ text: "Provider busy", tone: "danger", retryable: true });
    expect(aiError(new ApiError(502, "AI_PROVIDER_ERROR", "Bad key", { retryable: false })).retryable).toBe(false);
    expect(aiError(new Error("offline")).text).toBe("offline");
  });
});

describe("usage", () => {
  const usage = { month_start: "", input_tokens: 600, output_tokens: 400, calls: 1, used_tokens: 1000, budget_tokens: 4000, remaining_tokens: 3000, configured: true };
  it("computes the whole percent used with integers, capped at 100", () => {
    expect(usageShare(usage)).toBe(25);
    expect(usageShare({ used_tokens: 5000, budget_tokens: 4000 })).toBe(100);
    expect(usageShare({ used_tokens: 0, budget_tokens: 0 })).toBe(100);
  });
  it("words the month and the call", () => {
    expect(usageSummary(usage)).toBe("1,000 of 4,000 tokens used this month · 3,000 left · 1 call");
    expect(callUsageLine({ input_tokens: 1200, output_tokens: 80, calls: 1, models: ["m-fast"] })).toBe("This call used 1,200 input and 80 output tokens · m-fast.");
  });
});

describe("result text", () => {
  it("splits paragraphs on blank lines", () => {
    expect(paragraphs("One.\n\n  Two.\n\n\n")).toEqual(["One.", "Two."]);
    expect(paragraphs("")).toEqual([]);
  });
  it("warns only when figures are unverified, and when trades were not seen", () => {
    expect(unverifiedWarning([])).toBeNull();
    expect(unverifiedWarning(["12.5%", "300"])).toBe("These figures are not in the stored result: 12.5%, 300");
    expect(omittedLine(0)).toBeNull();
    expect(omittedLine(1)).toContain("1 trade ");
    expect(omittedLine(40)).toContain("40 trades");
  });
});

describe("provider form", () => {
  const input = { label: "Main", budget: "500000", secrets: { api_key: "sk-1", region: "eu" }, models: { strategy_draft: "m-fast", explain_backtest: "" } };
  it("requires a label, a whole-token budget and the key on create only", () => {
    expect(aiFormProblems(provider, { ...input, label: " ", budget: "1.5", secrets: {} }, false)).toEqual({ label: "Enter a label.", budget: "Enter a whole number of tokens.", api_key: "API key is required." });
    expect(aiFormProblems(provider, { ...input, secrets: {} }, true)).toEqual({});
  });
  it("sends the key as a secret, other fields and models in config, and a numeric budget", () => {
    expect(aiBody(provider, input)).toEqual({ secrets: { api_key: "sk-1" }, config: { monthly_token_budget: 500000, region: "eu", model_strategy_draft: "m-fast" } });
  });
  it("leaves a blank key out so the saved one is kept", () => {
    expect(aiBody(provider, { ...input, secrets: {} }).secrets).toEqual({});
  });
});
