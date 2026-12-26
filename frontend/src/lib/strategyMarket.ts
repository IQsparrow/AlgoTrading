import type { AppSide } from "../api/types";

/** The part of a list that belongs to one side of the app. An item without the label is kept, and so is the one in use. */
export function forSide<T extends { id: string; markets?: AppSide[] }>(list: T[], side: AppSide, keepId = ""): T[] {
  return list.filter((item) => item.markets === undefined || item.markets.includes(side) || item.id === keepId);
}
