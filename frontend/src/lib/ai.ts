import { ApiError } from "../api/client";
import type { AiCallUsage, AiConnection, AiProvider, AiUsage } from "../api/ai";

export const USE_CASE_LABELS: Record<string, string> = {
  strategy_draft: "Model for strategy drafts",
  explain_backtest: "Model for backtest commentary",
  telegram_parse: "Model for reading Telegram signals",
  orderflow_analysis: "Model for the order flow analyst",
};

export interface AiErrorInfo {
  text: string;
  tone: "warn" | "danger";
  /** AI_NOT_CONFIGURED: offer the link to Settings → AI. */
  notConfigured: boolean;
  retryable: boolean;
}

export function aiError(err: unknown): AiErrorInfo {
  if (err instanceof ApiError) {
    if (err.code === "AI_NOT_CONFIGURED") return { text: "No AI provider is set up yet.", tone: "warn", notConfigured: true, retryable: false };
    if (err.code === "AI_BUDGET_EXCEEDED") return { text: "The monthly AI token budget is used up. Raise it in Settings → AI.", tone: "warn", notConfigured: false, retryable: false };
    const retryable = err.code === "AI_PROVIDER_ERROR" && (err.details as { retryable?: boolean } | null | undefined)?.retryable === true;
    return { text: err.message, tone: "danger", notConfigured: false, retryable };
  }
  return { text: err instanceof Error ? err.message : "The request failed.", tone: "danger", notConfigured: false, retryable: false };
}

export function formatTokens(count: number): string {
  return count.toLocaleString("en-US");
}

/** Whole percent of the budget used, capped at 100; a zero budget reads as full. */
export function usageShare(usage: Pick<AiUsage, "used_tokens" | "budget_tokens">): number {
  if (usage.budget_tokens <= 0) return 100;
  return Math.min(100, Math.floor((usage.used_tokens * 100) / usage.budget_tokens));
}

export function usageSummary(usage: AiUsage): string {
  return `${formatTokens(usage.used_tokens)} of ${formatTokens(usage.budget_tokens)} tokens used this month · ${formatTokens(usage.remaining_tokens)} left · ${usage.calls} call${usage.calls === 1 ? "" : "s"}`;
}

export function callUsageLine(usage: AiCallUsage): string {
  const models = usage.models.length > 0 ? ` · ${usage.models.join(", ")}` : "";
  return `This call used ${formatTokens(usage.input_tokens)} input and ${formatTokens(usage.output_tokens)} output tokens${models}.`;
}

export function paragraphs(text: string): string[] {
  return text.split(/\n\s*\n/).map((p) => p.trim()).filter((p) => p !== "");
}

export function unverifiedWarning(numbers: string[]): string | null {
  return numbers.length === 0 ? null : `These figures are not in the stored result: ${numbers.join(", ")}`;
}

export function omittedLine(count: number): string | null {
  return count > 0 ? `The AI did not see ${count} trade${count === 1 ? "" : "s"} (the list was too long to send).` : null;
}

export interface AiFormInput {
  label: string;
  budget: string;
  secrets: Record<string, string>;
  models: Record<string, string>;
}

export function aiFormProblems(provider: AiProvider, input: AiFormInput, editing: boolean): Record<string, string> {
  const problems: Record<string, string> = {};
  if (input.label.trim() === "") problems.label = "Enter a label.";
  if (!/^[1-9]\d*$/.test(input.budget.trim())) problems.budget = "Enter a whole number of tokens.";
  for (const field of provider.fields) {
    if (field.required && !editing && (input.secrets[field.name] ?? "").trim() === "") problems[field.name] = `${field.label} is required.`;
  }
  return problems;
}

/** Provider fields that are not secret live in config; secrets go in their own map and are sent only when typed. */
export function aiBody(provider: AiProvider, input: AiFormInput): { secrets: Record<string, string>; config: Record<string, string | number> } {
  const secrets: Record<string, string> = {};
  const config: Record<string, string | number> = { monthly_token_budget: Number(input.budget.trim()) };
  for (const field of provider.fields) {
    const value = (input.secrets[field.name] ?? "").trim();
    if (value === "") continue;
    if (field.secret) secrets[field.name] = value;
    else config[field.name] = value;
  }
  for (const [useCase, model] of Object.entries(input.models)) {
    if (model !== "") config[`model_${useCase}`] = model;
  }
  return { secrets, config };
}

export function modelFor(connection: AiConnection, provider: AiProvider | undefined, useCase: string): string {
  const chosen = connection.config[`model_${useCase}`];
  return typeof chosen === "string" && chosen !== "" ? chosen : (provider?.default_model ?? "default");
}
