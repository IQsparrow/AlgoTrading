/* Pixel geometry for chart drawings. Stored prices are never computed with: they come from, and go back to, the chart's own scales. */

export interface Pt {
  x: number;
  y: number;
}

export interface Bounds {
  width: number;
  height: number;
}

export type Shape =
  | { kind: "hline"; y: number }
  | { kind: "vline"; x: number }
  | { kind: "trend"; a: Pt; b: Pt }
  | { kind: "rect"; a: Pt; b: Pt };

export type Primitive =
  | { type: "line"; x1: number; y1: number; x2: number; y2: number }
  | { type: "rect"; x: number; y: number; width: number; height: number };

export const HIT_TOLERANCE = 6;

export function distance(a: Pt, b: Pt): number {
  return Math.hypot(a.x - b.x, a.y - b.y);
}

export function distanceToSegment(p: Pt, a: Pt, b: Pt): number {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const lengthSquared = dx * dx + dy * dy;
  if (lengthSquared === 0) return distance(p, a);
  const t = Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / lengthSquared));
  return distance(p, { x: a.x + t * dx, y: a.y + t * dy });
}

export function normalizeRect(a: Pt, b: Pt): { x: number; y: number; width: number; height: number } {
  return { x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), width: Math.abs(a.x - b.x), height: Math.abs(a.y - b.y) };
}

/** A rectangle is hit anywhere inside it or within the tolerance of its edge. */
export function hitTest(shape: Shape, p: Pt, tolerance = HIT_TOLERANCE): boolean {
  switch (shape.kind) {
    case "hline": return Math.abs(p.y - shape.y) <= tolerance;
    case "vline": return Math.abs(p.x - shape.x) <= tolerance;
    case "trend": return distanceToSegment(p, shape.a, shape.b) <= tolerance;
    case "rect": {
      const r = normalizeRect(shape.a, shape.b);
      return p.x >= r.x - tolerance && p.x <= r.x + r.width + tolerance && p.y >= r.y - tolerance && p.y <= r.y + r.height + tolerance;
    }
  }
}

/** The topmost (last) shape under the point, or null. */
export function pickShape<T extends { shape: Shape }>(items: T[], p: Pt, tolerance = HIT_TOLERANCE): T | null {
  for (let i = items.length - 1; i >= 0; i -= 1) {
    const item = items[i];
    if (item && hitTest(item.shape, p, tolerance)) return item;
  }
  return null;
}

export function clamp(value: number, low: number, high: number): number {
  return Math.min(high, Math.max(low, value));
}

export function clampPoint(p: Pt, bounds: Bounds): Pt {
  return { x: clamp(p.x, 0, bounds.width), y: clamp(p.y, 0, bounds.height) };
}

function extent(shape: Shape): { minX: number; maxX: number; minY: number; maxY: number } {
  switch (shape.kind) {
    case "hline": return { minX: 0, maxX: 0, minY: shape.y, maxY: shape.y };
    case "vline": return { minX: shape.x, maxX: shape.x, minY: 0, maxY: 0 };
    default: return { minX: Math.min(shape.a.x, shape.b.x), maxX: Math.max(shape.a.x, shape.b.x), minY: Math.min(shape.a.y, shape.b.y), maxY: Math.max(shape.a.y, shape.b.y) };
  }
}

/** Moves a shape without deforming it; the move stops where the shape would leave the bounds. */
export function translateShape(shape: Shape, dx: number, dy: number, bounds: Bounds): Shape {
  const e = extent(shape);
  const mx = shape.kind === "hline" ? 0 : clamp(dx, -e.minX, bounds.width - e.maxX);
  const my = shape.kind === "vline" ? 0 : clamp(dy, -e.minY, bounds.height - e.maxY);
  switch (shape.kind) {
    case "hline": return { kind: "hline", y: shape.y + my };
    case "vline": return { kind: "vline", x: shape.x + mx };
    default: return { kind: shape.kind, a: { x: shape.a.x + mx, y: shape.a.y + my }, b: { x: shape.b.x + mx, y: shape.b.y + my } };
  }
}

/**
 * What to paint. With `maxX` (the replay cursor) nothing is drawn to its right, so a drawing never
 * reaches into bars the user has not reached yet.
 */
export function toPrimitive(shape: Shape, bounds: Bounds, maxX?: number): Primitive | null {
  const limit = maxX === undefined ? bounds.width : Math.min(bounds.width, maxX);
  switch (shape.kind) {
    case "hline": return limit < 0 ? null : { type: "line", x1: 0, y1: shape.y, x2: limit, y2: shape.y };
    case "vline": return shape.x < 0 || shape.x > limit ? null : { type: "line", x1: shape.x, y1: 0, x2: shape.x, y2: bounds.height };
    case "trend": {
      const [left, right] = shape.a.x <= shape.b.x ? [shape.a, shape.b] : [shape.b, shape.a];
      if (left.x > limit) return null;
      if (right.x <= limit) return { type: "line", x1: left.x, y1: left.y, x2: right.x, y2: right.y };
      const t = (limit - left.x) / (right.x - left.x);
      return { type: "line", x1: left.x, y1: left.y, x2: limit, y2: left.y + t * (right.y - left.y) };
    }
    case "rect": {
      const r = normalizeRect(shape.a, shape.b);
      if (r.x > limit) return null;
      return { type: "rect", x: r.x, y: r.y, width: Math.min(r.x + r.width, limit) - r.x, height: r.height };
    }
  }
}

/* Time and price conversion helpers. */

/** The logical bar index of a time, interpolated between bars and extrapolated past the ends by `step` seconds per bar. */
export function timeToLogical(times: number[], time: number, step: number): number {
  const n = times.length;
  if (n === 0) return 0;
  const first = times[0] as number;
  const last = times[n - 1] as number;
  if (time <= first) return (time - first) / step;
  if (time >= last) return n - 1 + (time - last) / step;
  let low = 0;
  let high = n - 1;
  while (high - low > 1) {
    const mid = (low + high) >> 1;
    if ((times[mid] as number) <= time) low = mid;
    else high = mid;
  }
  const a = times[low] as number;
  const b = times[high] as number;
  return low + (time - a) / (b - a);
}

export function logicalToTime(times: number[], logical: number, step: number): number {
  const n = times.length;
  if (n === 0) return 0;
  const first = times[0] as number;
  const last = times[n - 1] as number;
  if (logical <= 0) return Math.round(first + logical * step);
  if (logical >= n - 1) return Math.round(last + (logical - (n - 1)) * step);
  const i = Math.floor(logical);
  const a = times[i] as number;
  const b = times[i + 1] as number;
  return Math.round(a + (logical - i) * (b - a));
}

/** Seconds per bar, from the newest two bars; used only to place points past the loaded bars. */
export function barStepSeconds(times: number[], fallback = 60): number {
  const n = times.length;
  if (n < 2) return fallback;
  const step = (times[n - 1] as number) - (times[n - 2] as number);
  return step > 0 ? step : fallback;
}

/** A price read off the chart as a string, at most 4 decimals and at least 2. */
export function priceString(value: number): string {
  const text = value.toFixed(4).replace(/0+$/, "");
  const [whole = "0", frac = ""] = text.split(".");
  return `${whole}.${frac.padEnd(2, "0")}`;
}
