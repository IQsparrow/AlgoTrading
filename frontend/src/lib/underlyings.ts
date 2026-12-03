import type { Underlying, UnderlyingExchange, UnderlyingKind } from "../api/fno";

export interface UnderlyingGroup {
  id: string;
  label: string;
  items: Underlying[];
}

const KIND_ORDER: UnderlyingKind[] = ["index", "stock"];
const EXCHANGE_ORDER: UnderlyingExchange[] = ["NSE", "BSE"];
const KIND_LABEL: Record<UnderlyingKind, string> = { index: "Indices", stock: "Stocks" };

/** Indices before stocks, NSE before BSE; the server's key order is kept inside a group. Empty groups are dropped. */
export function groupUnderlyings(items: Underlying[]): UnderlyingGroup[] {
  const groups: UnderlyingGroup[] = [];
  for (const kind of KIND_ORDER) {
    for (const exchange of EXCHANGE_ORDER) {
      const members = items.filter((item) => item.kind === kind && item.exchange === exchange);
      if (members.length > 0) {
        groups.push({ id: `${kind}-${exchange}`, label: `${KIND_LABEL[kind]} · ${exchange}`, items: members });
      }
    }
  }
  return groups;
}

export function lotSizeText(item: Pick<Underlying, "lot_size">): string {
  return item.lot_size === null ? "" : `lot ${item.lot_size}`;
}

/** Short tags for names that are not plain active broker names. */
export function underlyingTags(item: Pick<Underlying, "active" | "sample">): string[] {
  return [...(item.active ? [] : ["inactive"]), ...(item.sample ? ["sample"] : [])];
}
