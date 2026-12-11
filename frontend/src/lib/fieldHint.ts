/** A hint short enough to be a unit or a word ("IST", "HH:MM IST", "Optional", "INR"): shown beside the label. */
export function isUnitHint(hint: string): boolean {
  return hint.length <= 16 && !/[.,;:!?]\s|[.!?]$/.test(hint);
}
