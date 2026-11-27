/** Chart drawings, kept in this browser per instrument and timeframe. Prices are strings; times are UTC seconds. */
export const DRAWINGS_VERSION = 1;
export const MAX_DRAWINGS = 200;

export type DrawingTool = "select" | "hline" | "trend" | "vline" | "rect";

export interface AnchorPoint {
  time: number;
  price: string;
}

export type Drawing =
  | { id: string; kind: "hline"; price: string }
  | { id: string; kind: "vline"; time: number }
  | { id: string; kind: "trend"; a: AnchorPoint; b: AnchorPoint }
  | { id: string; kind: "rect"; a: AnchorPoint; b: AnchorPoint };

export type DrawingsStatus = "ok" | "empty" | "version" | "corrupt";

export function drawingsKey(instrumentId: string, timeframe: string): string {
  return `algo.drawings.v${DRAWINGS_VERSION}.${instrumentId}.${timeframe}`;
}

const PRICE = /^-?\d+(\.\d+)?$/;

function isPrice(value: unknown): value is string {
  return typeof value === "string" && PRICE.test(value);
}

function isTime(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function isAnchor(value: unknown): value is AnchorPoint {
  const v = value as { time?: unknown; price?: unknown } | null;
  return typeof v === "object" && v !== null && isTime(v.time) && isPrice(v.price);
}

export function isDrawing(value: unknown): value is Drawing {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  if (typeof v.id !== "string" || v.id === "") return false;
  switch (v.kind) {
    case "hline": return isPrice(v.price);
    case "vline": return isTime(v.time);
    case "trend":
    case "rect": return isAnchor(v.a) && isAnchor(v.b);
    default: return false;
  }
}

export interface ReadResult {
  drawings: Drawing[];
  status: DrawingsStatus;
}

/** Bad JSON, a foreign shape or another version reads as no drawings; bad single items are dropped. */
export function readDrawings(storage: Pick<Storage, "getItem">, key: string): ReadResult {
  const raw = storage.getItem(key);
  if (raw === null) return { drawings: [], status: "empty" };
  try {
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) return { drawings: [], status: "corrupt" };
    const payload = parsed as { version?: unknown; drawings?: unknown };
    if (payload.version !== DRAWINGS_VERSION) return { drawings: [], status: "version" };
    if (!Array.isArray(payload.drawings)) return { drawings: [], status: "corrupt" };
    return { drawings: payload.drawings.filter(isDrawing).slice(0, MAX_DRAWINGS), status: "ok" };
  } catch {
    return { drawings: [], status: "corrupt" };
  }
}

export function loadDrawings(storage: Pick<Storage, "getItem">, key: string): Drawing[] {
  return readDrawings(storage, key).drawings;
}

/** An empty list removes the key. Returns false when the browser refuses the write. */
export function saveDrawings(storage: Pick<Storage, "setItem" | "removeItem">, key: string, drawings: Drawing[]): boolean {
  try {
    if (drawings.length === 0) storage.removeItem(key);
    else storage.setItem(key, JSON.stringify({ version: DRAWINGS_VERSION, drawings: drawings.slice(0, MAX_DRAWINGS) }));
    return true;
  } catch {
    return false;
  }
}

export function newDrawingId(): string {
  return `d${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
}

type SavedListener = (key: string, origin: string) => void;
const savedListeners = new Set<SavedListener>();

/** Tells other panes showing the same instrument and timeframe that a list was saved, so they reload it. */
export function announceDrawingsSaved(key: string, origin: string): void {
  for (const listener of [...savedListeners]) listener(key, origin);
}

export function onDrawingsSaved(listener: SavedListener): () => void {
  savedListeners.add(listener);
  return () => savedListeners.delete(listener);
}
