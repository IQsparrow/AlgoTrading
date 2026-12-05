import type { Instrument } from "../api/types";

/** Saved watchlists, kept in this browser. Each list holds instruments as the instruments API returned them. */
export const WATCHLIST_VERSION = 1;
export const WATCHLIST_KEY = `algo.watchlists.v${WATCHLIST_VERSION}`;
export const MAX_LISTS = 20;
export const MAX_ITEMS = 100;
export const MAX_NAME_LENGTH = 40;
export const DEFAULT_LIST_NAME = "My watchlist";

export interface Watchlist {
  id: string;
  name: string;
  items: Instrument[];
}

export interface WatchlistState {
  lists: Watchlist[];
  activeId: string;
  /** True once the first-use list has been filled, so emptying it is never undone. */
  seeded: boolean;
}

export type Edit = { ok: true; state: WatchlistState } | { ok: false; error: string };
export type LoadStatus = "ok" | "empty" | "version" | "corrupt";

export function newListId(): string {
  return `w${Date.now().toString(36)}${Math.random().toString(36).slice(2, 7)}`;
}

export function defaultState(): WatchlistState {
  const id = newListId();
  return { lists: [{ id, name: DEFAULT_LIST_NAME, items: [] }], activeId: id, seeded: false };
}

/** Forex pairs belong to the forex workspace, never to the Indian watchlist. */
export function isForex(item: { exchange?: string; segment?: string }): boolean {
  const exchange = (item.exchange ?? "").toUpperCase();
  const segment = (item.segment ?? "").toUpperCase();
  return exchange === "FX" || segment === "FX" || segment === "FOREX";
}

/** A usable instrument read back from storage; forex pairs never qualify. */
export function isInstrument(value: unknown): value is Instrument {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  return typeof v.id === "string" && v.id !== "" && typeof v.symbol === "string" && v.symbol !== "" && typeof v.segment === "string" && typeof v.name === "string"
    && !isForex({ exchange: typeof v.exchange === "string" ? v.exchange : "", segment: v.segment });
}

function cleanName(name: string): string {
  return name.trim().replace(/\s+/g, " ");
}

export function nameProblem(state: WatchlistState, name: string, exceptId?: string): string | null {
  const clean = cleanName(name);
  if (clean === "") return "Name the list.";
  if (clean.length > MAX_NAME_LENGTH) return `Keep the name to ${MAX_NAME_LENGTH} characters.`;
  if (state.lists.some((l) => l.id !== exceptId && l.name.toLowerCase() === clean.toLowerCase())) return "A list with this name already exists.";
  return null;
}

/** Reads one stored state. A foreign version, broken JSON or an unusable shape gives the default; bad items are dropped. */
export function loadWatchlists(storage: Pick<Storage, "getItem">): { state: WatchlistState; status: LoadStatus } {
  const raw = storage.getItem(WATCHLIST_KEY);
  if (raw === null) return { state: defaultState(), status: "empty" };
  try {
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) return { state: defaultState(), status: "corrupt" };
    const payload = parsed as { version?: unknown; lists?: unknown; activeId?: unknown; seeded?: unknown };
    if (payload.version !== WATCHLIST_VERSION) return { state: defaultState(), status: "version" };
    if (!Array.isArray(payload.lists)) return { state: defaultState(), status: "corrupt" };
    const seen = new Set<string>();
    const lists: Watchlist[] = [];
    for (const entry of payload.lists.slice(0, MAX_LISTS)) {
      const e = entry as { id?: unknown; name?: unknown; items?: unknown } | null;
      if (typeof e !== "object" || e === null || typeof e.id !== "string" || e.id === "" || seen.has(e.id) || typeof e.name !== "string" || cleanName(e.name) === "") continue;
      seen.add(e.id);
      const ids = new Set<string>();
      const items = (Array.isArray(e.items) ? e.items : []).filter(isInstrument).filter((i) => !ids.has(i.id) && ids.add(i.id)).slice(0, MAX_ITEMS);
      lists.push({ id: e.id, name: cleanName(e.name).slice(0, MAX_NAME_LENGTH), items });
    }
    if (lists.length === 0) return { state: defaultState(), status: "corrupt" };
    const activeId = lists.some((l) => l.id === payload.activeId) ? (payload.activeId as string) : (lists[0] as Watchlist).id;
    return { state: { lists, activeId, seeded: payload.seeded === true }, status: "ok" };
  } catch {
    return { state: defaultState(), status: "corrupt" };
  }
}

/** Returns false when the browser refuses the write. */
export function saveWatchlists(storage: Pick<Storage, "setItem">, state: WatchlistState): boolean {
  try {
    storage.setItem(WATCHLIST_KEY, JSON.stringify({ version: WATCHLIST_VERSION, ...state }));
    return true;
  } catch {
    return false;
  }
}

export function activeList(state: WatchlistState): Watchlist {
  return state.lists.find((l) => l.id === state.activeId) ?? (state.lists[0] as Watchlist);
}

function mapList(state: WatchlistState, id: string, change: (list: Watchlist) => Watchlist): WatchlistState {
  return { ...state, lists: state.lists.map((l) => (l.id === id ? change(l) : l)) };
}

export function createList(state: WatchlistState, name: string): Edit {
  const problem = nameProblem(state, name);
  if (problem) return { ok: false, error: problem };
  if (state.lists.length >= MAX_LISTS) return { ok: false, error: `You can keep up to ${MAX_LISTS} lists.` };
  const list: Watchlist = { id: newListId(), name: cleanName(name), items: [] };
  return { ok: true, state: { ...state, lists: [...state.lists, list], activeId: list.id, seeded: true } };
}

export function renameList(state: WatchlistState, id: string, name: string): Edit {
  const problem = nameProblem(state, name, id);
  if (problem) return { ok: false, error: problem };
  return { ok: true, state: mapList(state, id, (l) => ({ ...l, name: cleanName(name) })) };
}

/** Deleting the last list leaves a fresh empty one, so there is always a list to use. */
export function deleteList(state: WatchlistState, id: string): WatchlistState {
  const lists = state.lists.filter((l) => l.id !== id);
  if (lists.length === 0) {
    const fresh = defaultState();
    return { ...fresh, seeded: true };
  }
  return { ...state, lists, activeId: state.activeId === id ? (lists[0] as Watchlist).id : state.activeId };
}

export function setActive(state: WatchlistState, id: string): WatchlistState {
  return state.lists.some((l) => l.id === id) ? { ...state, activeId: id } : state;
}

export function addItem(state: WatchlistState, listId: string, item: Instrument): Edit {
  if (isForex(item)) return { ok: false, error: "Forex pairs live in the forex workspace, not in this watchlist." };
  const list = state.lists.find((l) => l.id === listId);
  if (!list) return { ok: false, error: "That list no longer exists." };
  if (list.items.some((i) => i.id === item.id)) return { ok: false, error: `${item.symbol} is already in ${list.name}.` };
  if (list.items.length >= MAX_ITEMS) return { ok: false, error: `A list holds up to ${MAX_ITEMS} instruments.` };
  return { ok: true, state: mapList(state, listId, (l) => ({ ...l, items: [...l.items, item] })) };
}

export function removeItem(state: WatchlistState, listId: string, instrumentId: string): WatchlistState {
  return mapList(state, listId, (l) => ({ ...l, items: l.items.filter((i) => i.id !== instrumentId) }));
}

/** Moves one instrument a place up (-1) or down (+1); at either end nothing changes. */
export function moveItem(state: WatchlistState, listId: string, instrumentId: string, delta: -1 | 1): WatchlistState {
  return mapList(state, listId, (l) => {
    const from = l.items.findIndex((i) => i.id === instrumentId);
    const to = from + delta;
    if (from === -1 || to < 0 || to >= l.items.length) return l;
    const items = [...l.items];
    const [moved] = items.splice(from, 1);
    items.splice(to, 0, moved as Instrument);
    return { ...l, items };
  });
}

/** First-use content: marks the default list filled and puts the given instruments in it, once. */
export function seedState(state: WatchlistState, items: Instrument[]): WatchlistState {
  if (state.seeded) return state;
  const fixed = [
    ["NIFTY 50"],
    ["NIFTY BANK", "BANKNIFTY"],
    ["NIFTY FIN SERVICE", "FINNIFTY"],
    ["NIFTY MID SELECT", "MIDCPNIFTY"],
    ["SENSEX"],
    ["INDIA VIX", "INDIAVIX"],
  ];
  const clean = fixed
    .map((names) =>
      items.find((i) =>
        names.some((name) => i.symbol.toUpperCase() === name),
      ),
    )
    .filter((i): i is Instrument => i !== undefined && !isForex(i));
  const namedSeed = clean.length > 0;
  const chosen = namedSeed
    ? clean.slice(0, 6)
    : items.filter((i) => !isForex(i)).slice(0, 5);
  return { ...mapList(state, state.activeId, (l) => (l.items.length === 0 ? { ...l, items: chosen } : l)), seeded: true };
}
