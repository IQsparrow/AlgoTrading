import type { RateField, RateSet, RateValues } from "../api/rates";
import { formatPercent } from "./format";

export const MARGIN_KEY = "margin_pct";
export const DEFAULT_MARGIN = "DEFAULT";

export interface MarginRow {
  name: string;
  value: string;
}

export interface RateForm {
  /** Amount and fraction fields; equity ones are keyed "equity_intraday.<key>". */
  flat: Record<string, string>;
  margin: MarginRow[];
}

/** Where a field lives in the form: the key itself for F&O, a prefixed key for equity. */
export function fieldPath(field: Pick<RateField, "key" | "group">): string {
  return field.group === "equity_intraday" ? `equity_intraday.${field.key}` : field.key;
}

export function formFromValues(values: RateValues, fields: RateField[]): RateForm {
  const equity = (values.equity_intraday ?? {}) as Record<string, string>;
  const flat: Record<string, string> = {};
  for (const field of fields) {
    if (field.kind === "fraction_map") continue;
    const raw = field.group === "equity_intraday" ? equity[field.key] : values[field.key];
    flat[fieldPath(field)] = typeof raw === "string" ? raw : "";
  }
  const margin = (values[MARGIN_KEY] ?? {}) as Record<string, string>;
  return { flat, margin: Object.entries(margin).map(([name, value]) => ({ name, value })) };
}

/** Only what differs from the built-in values is sent (docs/22 B-21); margin goes whole when any row differs. */
export function valuesFromForm(form: RateForm, builtin: RateValues, fields: RateField[]): RateValues {
  const base = formFromValues(builtin, fields);
  const out: RateValues = {};
  const equity: Record<string, string> = {};
  for (const field of fields) {
    if (field.kind === "fraction_map") continue;
    const path = fieldPath(field);
    const value = form.flat[path]?.trim() ?? "";
    if (value === base.flat[path]) continue;
    if (field.group === "equity_intraday") equity[field.key] = value;
    else out[field.key] = value;
  }
  if (Object.keys(equity).length > 0) out.equity_intraday = equity;
  if (marginChanged(form.margin, base.margin)) {
    out[MARGIN_KEY] = Object.fromEntries(form.margin.map((row) => [row.name.trim(), row.value.trim()]));
  }
  return out;
}

export function marginChanged(rows: MarginRow[], builtin: MarginRow[]): boolean {
  const a = rows.map((r) => `${r.name.trim()}=${r.value.trim()}`).sort().join("|");
  const b = builtin.map((r) => `${r.name}=${r.value}`).sort().join("|");
  return a !== b;
}

/** True when a value is not the built-in one. Compared as text on purpose: "0.10" and "0.1" differ. */
export function differsFromBuiltin(path: string, form: RateForm, builtin: RateForm): boolean {
  return (form.flat[path] ?? "") !== (builtin.flat[path] ?? "");
}

const DECIMAL = /^\d+(\.\d+)?$/;

/** A non-empty, non-negative decimal; fractions also may not exceed 1. */
export function rateProblem(kind: RateField["kind"], text: string): string | null {
  const value = text.trim();
  if (!DECIMAL.test(value)) return "Enter a number such as 0.0003.";
  if (kind !== "amount" && Number(value) > 1) return "A fraction cannot be more than 1.";
  return null;
}

/** Every problem keyed by form path (margin rows use "margin.<index>", the DEFAULT rule uses "margin"). */
export function formProblems(form: RateForm, fields: RateField[]): Record<string, string> {
  const problems: Record<string, string> = {};
  for (const field of fields) {
    if (field.kind === "fraction_map") continue;
    const path = fieldPath(field);
    const problem = rateProblem(field.kind, form.flat[path] ?? "");
    if (problem) problems[path] = problem;
  }
  const seen = new Set<string>();
  form.margin.forEach((row, index) => {
    const name = row.name.trim();
    const problem = rateProblem("fraction", row.value);
    if (problem) problems[`margin.${index}`] = problem;
    else if (name === "") problems[`margin.${index}`] = "Enter an underlying name.";
    else if (seen.has(name)) problems[`margin.${index}`] = "This underlying is listed twice.";
    seen.add(name);
  });
  if (!form.margin.some((row) => row.name.trim() === DEFAULT_MARGIN)) problems.margin = "A DEFAULT row is required.";
  return problems;
}

/** A fraction shown as a percent beside its input; display only. */
export function percentHint(text: string): string {
  const value = text.trim();
  return DECIMAL.test(value) ? formatPercent(value, 4) : "";
}

export function groupFields(fields: RateField[]): { group: RateField["group"]; title: string; fields: RateField[] }[] {
  const titles: Record<RateField["group"], string> = { fno: "F&O", equity_intraday: "Equity intraday", margin: "Margin" };
  return (["fno", "equity_intraday", "margin"] as const)
    .map((group) => ({ group, title: titles[group], fields: fields.filter((f) => f.group === group) }))
    .filter((g) => g.fields.length > 0);
}

export interface InForce {
  title: string;
  asOf: string;
  tone: "warn" | "info";
  text: string;
}

export function inForceBanner(meta: { rate_set: { version: number; label: string } | null; rates_as_of: string; status: string; caveat: string }): InForce {
  const title = meta.rate_set ? `Rate set v${meta.rate_set.version} — ${meta.rate_set.label}` : "Built-in placeholder rates";
  const review = meta.status === "RATES_TO_REVIEW";
  return { title, asOf: meta.rate_set ? meta.rates_as_of : "", tone: review ? "warn" : "info", text: review ? meta.caveat : "Reviewed against the exchange and broker schedules." };
}

export function canEdit(set: Pick<RateSet, "status">): boolean {
  return set.status === "DRAFT";
}
