import type { BadgeVariant } from "../components/ui/Badge";
import type {
  CandidateTier, ImportConfidence, ImportResult, ImporterInfo, LevelEvidence, RiskEvidence, TradeDescription, TradeHistorySummary,
} from "../api/strategyImport";
import { formatAsOf } from "./market";

/** Importers that guess a bot's rules from its trades or its description (D109). Their drafts are hypotheses. */
const ANALYSER_IDS = ["trade_history", "bot_text", "bot_config"];

export const INSTRUMENT_OPTION = "instrument_id";
export const AI_CONSENT_OPTION = "ai_consent";

export const isAnalyser = (importerId: string): boolean => ANALYSER_IDS.includes(importerId);

export const HYPOTHESIS_WARNING =
  "This is a hypothesis about the bot, not its actual logic. Backtest it on dates the trades do not cover before you rely on it.";
export const TRADE_HISTORY_HINT =
  "Pick the instrument the bot traded and the bar size it most likely works on. The trades are compared with the bars stored here.";
export const AI_CONSENT_WARNING =
  "This text will be sent to your AI provider. Remove keys and account numbers first; lines that look like them are blanked before sending.";
export const CHANCE_WARNING = "The more rules are tried, the more likely one fits by chance.";

const ANALYSER_CONFIDENCE: Partial<Record<ImportConfidence, { label: string; variant: BadgeVariant }>> = {
  medium: { label: "Medium — a strong fit, still a hypothesis", variant: "review" },
  low: { label: "Low — weak or partial fit", variant: "review" },
  none: { label: "No draft", variant: "status" },
};

/** The confidence badge for an analyser result, or null to use the importer default. */
export const analyserConfidence = (importerId: string, confidence: ImportConfidence) =>
  isAnalyser(importerId) ? ANALYSER_CONFIDENCE[confidence] ?? null : null;

/** The values to send: only the options this importer declares, and only those with a value. */
export function optionsBody(importer: ImporterInfo, values: Record<string, string>): Record<string, string> | undefined {
  const body: Record<string, string> = {};
  for (const option of importer.options ?? []) {
    const value = values[option.name];
    if (value) body[option.name] = value;
  }
  return Object.keys(body).length > 0 ? body : undefined;
}

/** Run stays off while a required option is empty or the AI consent box is not ticked. */
export function optionsMissing(importer: ImporterInfo, values: Record<string, string>): boolean {
  return (importer.options ?? []).some((o) => (o.required || o.name === AI_CONSENT_OPTION) && !values[o.name]);
}

export interface Fact {
  label: string;
  value: string;
}

/** The ratio as text, "0.52" to "52%". Used only for display. */
export function percentText(ratio: string): string {
  const value = Number(ratio);
  return Number.isFinite(value) ? `${Math.round(value * 100)}%` : "--";
}

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
const pctOrDash = (value: string | null) => (value === null ? "--" : `${value}%`);

/** The bot's trades in numbers, one row per fact. */
export function descriptionRows(d: TradeDescription): Fact[] {
  const hold = d.holding_minutes;
  return [
    { label: "Trades", value: `${d.count} (${d.long} long, ${d.short} short)` },
    { label: "First entry (IST)", value: formatAsOf(d.first_entry) },
    { label: "Last exit (IST)", value: formatAsOf(d.last_exit) },
    { label: "Trading days", value: String(d.trading_days) },
    { label: "Holding time", value: `shortest ${hold.min} min · median ${hold.median} min · 90% under ${hold.p90} min · longest ${hold.max} min` },
    { label: "Closed the same day", value: d.same_day.all ? "All trades" : `${d.same_day.count} of ${d.count}` },
    { label: "Wins / losses / flat", value: `${d.wins} / ${d.losses} / ${d.flat}` },
    { label: "Win rate", value: percentText(d.win_rate) },
    { label: "Typical gain", value: pctOrDash(d.median_gain_pct) },
    { label: "Typical loss", value: pctOrDash(d.median_loss_pct) },
  ];
}

export interface BarRow {
  key: string;
  count: number;
  /** Width as a share of the largest count, 0 to 100. */
  width: number;
}

/** A tiny bar row per key, in the order the server sent unless `sorted` (JavaScript puts keys like "10" before "09"). */
export function barRows(counts: Record<string, number>, label: (key: string) => string = (k) => k, sorted = false): BarRow[] {
  const entries = Object.entries(counts);
  if (sorted) entries.sort(([a], [b]) => a.localeCompare(b));
  const most = Math.max(1, ...entries.map(([, n]) => n));
  return entries.map(([key, count]) => ({ key: label(key), count, width: Math.round((count / most) * 100) }));
}

export const hourLabel = (hour: string): string => `${hour}:00`;

function levelText(evidence: LevelEvidence, noun: string): string {
  if (!evidence.found) return "Not clear — default used";
  return `Found: ${evidence.value_pct}% (${evidence.at_level} of ${evidence.of} ${noun}, ${evidence.strength})`;
}

/** One row per setting the trades can hint at: "Found: 0.50% (21 of 30 losses, moderate)" or "Not clear — default used". */
export function riskRows(r: RiskEvidence): Fact[] {
  const rows: Fact[] = [
    { label: "Stop", value: levelText(r.stop, "losses") },
    { label: "Target", value: levelText(r.target, "wins") },
  ];
  if (r.reward_ratio) rows.push({ label: "Reward to risk", value: `${r.reward_ratio} to 1` });
  const t = r.time_exit;
  rows.push({
    label: "Time exit",
    value: t.found ? `Found: ${t.time} IST (${t.exits_at_time} of ${t.of} exits with no stop or target, ${t.strength})` : "Not clear — default used",
  });
  const s = r.session;
  rows.push({
    label: "Session",
    value: s.found ? `Found: entries from ${s.earliest_entry} to ${s.latest_entry} IST${s.start && s.end ? `, draft session ${s.start}–${s.end}` : ""}` : "Not clear — default used",
  });
  const z = r.sizing;
  rows.push({
    label: "Size",
    value: !z.found ? "Not clear — default used" : z.fixed_quantity !== undefined ? `Found: fixed quantity ${z.fixed_quantity}` : `Found: median quantity ${z.median_quantity}`,
  });
  return rows;
}

const REASON_LABEL = { stop: "Stop", target: "Target", time: "Time", other: "Other" } as const;

/** "Stop 12 · Target 8 · Time 3 · Other 4", or "" when nothing is known. */
export function exitReasonsText(reasons: RiskEvidence["exit_reasons"] | undefined): string {
  if (!reasons) return "";
  return (Object.keys(REASON_LABEL) as (keyof typeof REASON_LABEL)[])
    .filter((k) => reasons[k] !== undefined)
    .map((k) => `${REASON_LABEL[k]} ${reasons[k]}`)
    .join(" · ");
}

export const TIER: Record<CandidateTier, { label: string; variant: BadgeVariant }> = {
  strong: { label: "Strong", variant: "reviewed" },
  weak: { label: "Weak", variant: "review" },
  none: { label: "No better than chance", variant: "status" },
};

/** The `trade_history` summary, or null when the result is from another importer or holds no description. */
export function tradeHistorySummary(result: ImportResult): TradeHistorySummary | null {
  if (result.importer_id !== "trade_history") return null;
  const summary = result.summary as Partial<TradeHistorySummary>;
  return summary.description && typeof summary.description === "object" ? (summary as TradeHistorySummary) : null;
}

export interface AiStop {
  status: string;
  message: string;
  /** Offer the link to Settings → AI. */
  settings: boolean;
  /** Offer a Retry. */
  retry: boolean;
}

const AI_STOPS = ["not_configured", "budget_exceeded", "provider_error", "refused", "consent_needed"];

/** Why a `bot_text` run did not reach the AI or got nothing back, with the actions that make sense; null when the AI answered. */
export function aiStop(result: ImportResult): AiStop | null {
  if (result.importer_id !== "bot_text") return null;
  const ai = (result.summary as { ai?: { status?: string }; retryable?: boolean }).ai;
  const status = ai?.status;
  if (!status || !AI_STOPS.includes(status)) return null;
  const message = result.errors[0]?.message ?? result.notes[0] ?? "The AI did not draft anything.";
  const retryable = (result.summary as { retryable?: boolean }).retryable === true;
  return { status, message, settings: status === "not_configured" || status === "budget_exceeded", retry: status === "provider_error" && retryable };
}

/** "1,200 input and 300 output tokens in 1 call", or "" when the run reports no usage. */
export function aiUsageText(result: ImportResult): string {
  const usage = (result.summary as { ai?: { usage?: { input_tokens?: number; output_tokens?: number; calls?: number } } }).ai?.usage;
  if (!usage || usage.input_tokens === undefined || usage.output_tokens === undefined) return "";
  const calls = usage.calls ?? 1;
  return `${usage.input_tokens.toLocaleString("en-US")} input and ${usage.output_tokens.toLocaleString("en-US")} output tokens in ${plural(calls, "call")}`;
}
