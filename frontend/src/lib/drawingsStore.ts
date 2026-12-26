/** Chart drawings, kept in this browser per instrument and timeframe. Prices are strings; times are UTC seconds. */
export const DRAWINGS_VERSION = 1;
export const MAX_DRAWINGS = 200;

/** Drawings made of a list of anchor points (docs/16 section 11). */
export type PointKind =
  | "ray" | "extended" | "hray" | "channel" | "fib" | "fibext" | "abcd" | "xabcd" | "shoulders" | "long" | "short" | "brush" | "text" | "stamp"
  | "info" | "angle" | "arrow" | "cross" | "pitchfork" | "fibfan" | "fibtime" | "gannfan" | "circle" | "ellipse" | "triangle" | "polyline" | "highlighter"
  | "pricerange" | "daterange" | "range" | "callout" | "pricelabel";

/** Kinds drawn freehand or click by click, holding a varying number of points. */
export type OpenKind = "brush" | "highlighter" | "polyline";
export const OPEN_KINDS: readonly OpenKind[] = ["brush", "highlighter", "polyline"];
export const isOpenKind = (kind: string): kind is OpenKind => (OPEN_KINDS as readonly string[]).includes(kind);

/** `measure` and `zoom` act on the chart and are never saved. */
export type DrawingTool = "select" | "hline" | "trend" | "vline" | "rect" | PointKind | "measure" | "zoom";

export const MAX_BRUSH_POINTS = 500;
export const MAX_POLYLINE_POINTS = 30;
export const MAX_TEXT = 200;

/** How many points each kind holds; a brush stroke and a polyline hold 2 up to their limit. A position is entry, target, stop. */
export const POINT_COUNT: Record<Exclude<PointKind, OpenKind>, number> = {
  ray: 2, extended: 2, hray: 1, channel: 3, fib: 2, fibext: 3, abcd: 4, xabcd: 5, shoulders: 7, long: 3, short: 3, text: 1, stamp: 1,
  info: 2, angle: 2, arrow: 2, cross: 1, pitchfork: 3, fibfan: 2, fibtime: 2, gannfan: 2, circle: 2, ellipse: 2, triangle: 3,
  pricerange: 2, daterange: 2, range: 2, callout: 2, pricelabel: 1,
};

/** The most points a kind holds. */
export function maxPoints(kind: PointKind): number {
  if (kind === "polyline") return MAX_POLYLINE_POINTS;
  return isOpenKind(kind) ? MAX_BRUSH_POINTS : POINT_COUNT[kind];
}

/** Kinds that carry words: a note, a symbol, a callout. */
const WORD_KINDS: readonly string[] = ["text", "stamp", "callout"];

/* How a drawing looks. Only named colours of the theme, so a drawing follows light and dark. */
export const DRAWING_COLORS = ["default", "muted", "up", "down", "wait"] as const;
export type DrawingColor = (typeof DRAWING_COLORS)[number];
export const DRAWING_WIDTHS = [1, 2, 3, 4] as const;
export type DrawingWidth = (typeof DRAWING_WIDTHS)[number];
export const DRAWING_DASHES = ["solid", "dashed", "dotted"] as const;
export type DrawingDash = (typeof DRAWING_DASHES)[number];

export interface DrawingStyle {
  color?: DrawingColor;
  width?: DrawingWidth;
  dash?: DrawingDash;
}

function isStyle(value: unknown): value is DrawingStyle | undefined {
  if (value === undefined) return true;
  if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
  const v = value as Record<string, unknown>;
  const one = (key: string, allowed: readonly unknown[]) => v[key] === undefined || allowed.includes(v[key]);
  return one("color", DRAWING_COLORS) && one("width", DRAWING_WIDTHS) && one("dash", DRAWING_DASHES);
}

export interface AnchorPoint {
  time: number;
  price: string;
}

export type Drawing =
  | { id: string; kind: "hline"; price: string; style?: DrawingStyle }
  | { id: string; kind: "vline"; time: number; style?: DrawingStyle }
  | { id: string; kind: "trend"; a: AnchorPoint; b: AnchorPoint; style?: DrawingStyle }
  | { id: string; kind: "rect"; a: AnchorPoint; b: AnchorPoint; style?: DrawingStyle }
  | PointDrawing;

export interface PointDrawing {
  id: string;
  kind: PointKind;
  points: AnchorPoint[];
  /** The words of a text note or a callout, or the symbol of a stamp. */
  text?: string;
  style?: DrawingStyle;
}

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
  if (typeof v.id !== "string" || v.id === "" || !isStyle(v.style)) return false;
  switch (v.kind) {
    case "hline": return isPrice(v.price);
    case "vline": return isTime(v.time);
    case "trend":
    case "rect": return isAnchor(v.a) && isAnchor(v.b);
    default: return isPointDrawing(v);
  }
}

function isPointDrawing(v: Record<string, unknown>): boolean {
  const points = v.points;
  if (!Array.isArray(points) || !points.every(isAnchor)) return false;
  if (typeof v.kind !== "string") return false;
  if (isOpenKind(v.kind)) return points.length >= 2 && points.length <= maxPoints(v.kind);
  if (!Object.prototype.hasOwnProperty.call(POINT_COUNT, v.kind)) return false;
  if (points.length !== POINT_COUNT[v.kind as keyof typeof POINT_COUNT]) return false;
  if (WORD_KINDS.includes(v.kind)) return typeof v.text === "string" && v.text.length > 0 && v.text.length <= MAX_TEXT;
  return true;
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

/** A copy of a drawing a little later and lower, so it does not hide the one it was made from. */
export function duplicateDrawing(d: Drawing, stepSeconds: number): Drawing {
  const id = newDrawingId();
  const lower = (price: string): string => {
    const n = Number(price);
    const decimals = (price.split(".")[1] ?? "").length;
    return (n - Math.abs(n) * 0.002).toFixed(Math.max(2, decimals));
  };
  const move = (p: AnchorPoint): AnchorPoint => ({ time: p.time + stepSeconds * 3, price: lower(p.price) });
  switch (d.kind) {
    case "hline": return { ...d, id, price: lower(d.price) };
    case "vline": return { ...d, id, time: d.time + stepSeconds * 3 };
    case "trend":
    case "rect": return { ...d, id, a: move(d.a), b: move(d.b) };
    default: return { ...d, id, points: d.points.map(move) };
  }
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
