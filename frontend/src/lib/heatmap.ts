/** Heatmap colour steps (C-3, docs/16 section 8): 0.5, 1, 2 and 3 % either way; under 0.5 % is flat. No blue. */
export const HEAT_STEPS = [0.5, 1, 2, 3] as const;

/** "heat-flat", or "heat-up-1".."heat-up-4" / "heat-down-1".."heat-down-4" by the size of the change. */
export function heatClass(changePct: string): string {
  const pct = Number(changePct);
  if (!Number.isFinite(pct)) return "heat-flat";
  const level = HEAT_STEPS.filter((step) => Math.abs(pct) >= step).length;
  if (level === 0) return "heat-flat";
  return `heat-${pct > 0 ? "up" : "down"}-${level}`;
}

/** "+4.00%", "−2.50%", "0.00%": the sign is written, since colour alone must not carry it. */
export function signedPct(changePct: string): string {
  const pct = Number(changePct);
  if (!Number.isFinite(pct)) return "--";
  const body = Math.abs(pct).toFixed(2);
  return `${pct > 0 ? "+" : pct < 0 ? "−" : ""}${body}%`;
}

/** Turnover in rupees as crore or lakh: "₹1,234 Cr", "₹56.7 L". */
export function turnoverText(turnover: string): string {
  const value = Number(turnover);
  if (!Number.isFinite(value)) return "--";
  if (value >= 1e7) return `₹${Math.round(value / 1e7).toLocaleString("en-IN")} Cr`;
  if (value >= 1e5) return `₹${(value / 1e5).toFixed(1)} L`;
  return `₹${Math.round(value).toLocaleString("en-IN")}`;
}
