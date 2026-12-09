/** A table shows at most this many columns by default; a column chooser offers the rest (docs/30 section 3.7). */
export const DEFAULT_COLUMNS = 6;

/** The keys hidden by default: optional columns first, then the last ones; never the first or a pinned column. */
export function defaultHidden(columns: { key: string; optional?: boolean; pinned?: boolean }[]): string[] {
  const data = columns.filter((c) => !c.pinned);
  if (data.length <= DEFAULT_COLUMNS) return [];
  const extra = data.length - DEFAULT_COLUMNS;
  const rest = data.filter((c) => c !== columns[0]);
  const order = [...rest.filter((c) => c.optional).reverse(), ...rest.filter((c) => !c.optional).reverse()];
  return order.slice(0, extra).map((c) => c.key);
}
