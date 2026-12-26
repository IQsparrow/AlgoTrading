/* Pixel geometry for chart drawings. Stored prices come from, and go back to, the chart's own scales; nothing
 * trades on them. */
import type { PointKind } from "./drawingsStore";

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
  | { kind: "rect"; a: Pt; b: Pt }
  | PointShape;

/** A drawing made of points (docs/16 section 11). `labels`, `rows` and `text` are words to write, already worked out. */
export interface PointShape {
  kind: PointKind | "measure";
  pts: Pt[];
  labels?: string[];
  rows?: { y: number; label: string }[];
  text?: string;
}

export type Tone = "plain" | "up" | "down";

export type Mark =
  | { type: "line"; x1: number; y1: number; x2: number; y2: number; tone?: Tone; dashed?: boolean }
  | { type: "rect"; x: number; y: number; width: number; height: number; tone?: Tone; box?: boolean }
  | { type: "ellipse"; cx: number; cy: number; rx: number; ry: number }
  | { type: "path"; points: Pt[]; closed?: boolean; dashed?: boolean; solid?: boolean }
  | { type: "text"; x: number; y: number; text: string; anchor?: "start" | "middle" | "end"; tone?: Tone; big?: boolean };

export function isPointShape(shape: Shape): shape is PointShape {
  return "pts" in shape;
}

/** The line from `a` through `b`, run on to the edge of the bounds (both ways when `back`). */
function runOn(a: Pt, b: Pt, bounds: Bounds, back: boolean): [Pt, Pt] {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  if (dx === 0 && dy === 0) return [a, b];
  const far = (bounds.width + bounds.height) * 4;
  const scale = far / Math.hypot(dx, dy);
  const end = { x: a.x + dx * scale, y: a.y + dy * scale };
  return [back ? { x: a.x - dx * scale, y: a.y - dy * scale } : a, end];
}

const line = (a: Pt, b: Pt, extra: { tone?: Tone; dashed?: boolean } = {}): Mark => ({ type: "line", x1: a.x, y1: a.y, x2: b.x, y2: b.y, ...extra });

/** The share of the first move each line of a Fibonacci fan stands for. */
export const FAN_RATIOS = [0.236, 0.382, 0.5, 0.618, 0.786, 1];
/** Gann angles as price units per time unit; "1/1" passes through the second point. */
export const GANN_ANGLES: readonly [string, number, number][] = [["1/8", 1, 8], ["1/4", 1, 4], ["1/3", 1, 3], ["1/2", 1, 2], ["1/1", 1, 1], ["2/1", 2, 1], ["3/1", 3, 1], ["4/1", 4, 1], ["8/1", 8, 1]];
/** How many first-to-second-point spans from the start each Fibonacci time line stands. */
export const TIME_ZONES = [0, 1, 2, 3, 5, 8, 13, 21, 34, 55, 89];

const LABEL_HEIGHT = 22;
/** The width a label needs; text is not measured, so this is a close guess in the mono font. */
const labelWidth = (text: string): number => Math.max(24, [...text].length * 7.5 + 16);

/** A label in a box whose left middle is at `at`. */
function boxed(text: string | undefined, at: Pt): Mark[] {
  if (!text) return [];
  return [
    { type: "rect", x: at.x, y: at.y - LABEL_HEIGHT / 2, width: labelWidth(text), height: LABEL_HEIGHT, box: true },
    { type: "text", x: at.x + 8, y: at.y + 4, text, anchor: "start" },
  ];
}

/** The head of an arrow that ends at `tip`, coming from `from`. */
function arrowHead(from: Pt, tip: Pt, size = 10): Mark[] {
  const length = Math.hypot(tip.x - from.x, tip.y - from.y);
  if (length === 0) return [];
  const ux = (tip.x - from.x) / length;
  const uy = (tip.y - from.y) / length;
  const back = { x: tip.x - ux * size, y: tip.y - uy * size };
  const half = size * 0.45;
  return [{ type: "path", closed: true, solid: true, points: [tip, { x: back.x - uy * half, y: back.y + ux * half }, { x: back.x + uy * half, y: back.y - ux * half }] }];
}

/** The angle of the line from `a` to `b` on the screen, in degrees; up and to the right is positive. */
export function screenAngle(a: Pt, b: Pt): number {
  return (Math.atan2(a.y - b.y, b.x - a.x) * 180) / Math.PI;
}

/** What a point drawing paints, in pixels. */
export function marksOf(shape: PointShape, bounds: Bounds): Mark[] {
  const [a, b, c] = shape.pts;
  if (!a) return [];
  switch (shape.kind) {
    case "ray": return b ? [line(...runOn(a, b, bounds, false))] : [];
    case "extended": return b ? [line(...runOn(a, b, bounds, true))] : [];
    case "hray": return [line(a, { x: bounds.width, y: a.y }), ...words(shape.labels?.[0], { x: a.x + 4, y: a.y - 4 }, "start")];
    case "channel": {
      if (!b) return [];
      if (!c) return [line(a, b)];
      const slope = b.x === a.x ? 0 : (b.y - a.y) / (b.x - a.x);
      const offset = c.y - (a.y + slope * (c.x - a.x));
      const a2 = { x: a.x, y: a.y + offset };
      const b2 = { x: b.x, y: b.y + offset };
      return [
        { type: "path", points: [a, b, b2, a2], closed: true },
        line({ x: a.x, y: a.y + offset / 2 }, { x: b.x, y: b.y + offset / 2 }, { dashed: true }),
      ];
    }
    case "fib":
    case "fibext": {
      const anchors = shape.pts.slice(1).map((p, i) => line(shape.pts[i], p, { dashed: true }));
      const xs = shape.pts.map((p) => p.x);
      const left = shape.kind === "fibext" ? xs[xs.length - 1] : Math.min(...xs);
      const right = shape.kind === "fibext" ? left + Math.max(120, Math.max(...xs) - Math.min(...xs)) : Math.max(...xs);
      const levels = (shape.rows ?? []).flatMap((row): Mark[] => [
        line({ x: left, y: row.y }, { x: right, y: row.y }),
        { type: "text", x: left + 4, y: row.y - 3, text: row.label, anchor: "start" },
      ]);
      return [...anchors, ...levels];
    }
    case "abcd":
    case "xabcd":
    case "shoulders": {
      const out: Mark[] = [{ type: "path", points: shape.pts }];
      if (shape.kind === "xabcd" && shape.pts.length === 5) out.push({ type: "path", points: [shape.pts[0], shape.pts[2], shape.pts[4]], dashed: true });
      if (shape.kind === "shoulders" && shape.pts.length === 7) out.push(line(...runOn(shape.pts[2], shape.pts[4], bounds, true), { dashed: true }));
      shape.pts.forEach((p, i) => {
        const above = i === 0 ? (shape.pts[1]?.y ?? p.y) > p.y : (shape.pts[i - 1]?.y ?? p.y) > p.y;
        out.push(...words(shape.labels?.[i], { x: p.x, y: above ? p.y - 8 : p.y + 16 }, "middle"));
      });
      return out;
    }
    case "long":
    case "short": {
      // Points are entry, target, stop; the second and third carry the right edge.
      if (!b || !c) return [];
      const left = a.x;
      const width = Math.max(1, b.x - a.x);
      const box = (y1: number, y2: number, tone: Tone): Mark => ({ type: "rect", x: left, y: Math.min(y1, y2), width, height: Math.abs(y2 - y1), tone });
      return [
        box(a.y, b.y, "up"),
        box(a.y, c.y, "down"),
        line(a, { x: b.x, y: a.y }),
        ...words(shape.labels?.[0], { x: left + 4, y: a.y - 4 }, "start"),
        ...words(shape.labels?.[1], { x: left + 4, y: b.y < a.y ? b.y - 4 : b.y + 13 }, "start", "up"),
        ...words(shape.labels?.[2], { x: left + 4, y: c.y > a.y ? c.y + 13 : c.y - 4 }, "start", "down"),
      ];
    }
    case "brush":
    case "highlighter":
    case "polyline": return [{ type: "path", points: shape.pts }];
    case "info": return b ? [line(a, b), ...words(shape.labels?.[0], { x: (a.x + b.x) / 2, y: Math.min(a.y, b.y) - 8 }, "middle")] : [];
    case "angle": {
      if (!b) return [];
      const reach = Math.min(48, Math.hypot(b.x - a.x, b.y - a.y));
      return [
        line(a, b),
        line(a, { x: a.x + reach, y: a.y }, { dashed: true }),
        { type: "text", x: a.x + reach + 6, y: a.y + 4, text: `${screenAngle(a, b).toFixed(1)}°`, anchor: "start" },
      ];
    }
    case "arrow": return b ? [line(a, b), ...arrowHead(a, b)] : [];
    case "cross": return [
      line({ x: 0, y: a.y }, { x: bounds.width, y: a.y }),
      line({ x: a.x, y: 0 }, { x: a.x, y: bounds.height }),
      ...words(shape.labels?.[0], { x: bounds.width - 4, y: a.y - 4 }, "end"),
    ];
    case "pitchfork": {
      if (!b) return [];
      if (!c) return [line(a, b)];
      const mid = { x: (b.x + c.x) / 2, y: (b.y + c.y) / 2 };
      const along = (from: Pt): Pt => ({ x: from.x + mid.x - a.x, y: from.y + mid.y - a.y });
      return [line(...runOn(a, mid, bounds, false)), line(b, c), line(...runOn(b, along(b), bounds, false)), line(...runOn(c, along(c), bounds, false))];
    }
    case "fibfan": {
      if (!b) return [];
      return [
        line(a, b, { dashed: true }),
        ...FAN_RATIOS.flatMap((ratio): Mark[] => {
          const through = { x: b.x, y: a.y + (b.y - a.y) * ratio };
          return [line(...runOn(a, through, bounds, false)), { type: "text", x: through.x + 4, y: through.y - 3, text: String(ratio), anchor: "start" }];
        }),
      ];
    }
    case "gannfan": {
      if (!b) return [];
      return GANN_ANGLES.flatMap(([name, price, time]): Mark[] => {
        const through = price >= time ? { x: a.x + (b.x - a.x) / price, y: b.y } : { x: b.x, y: a.y + (b.y - a.y) / time };
        return [line(...runOn(a, through, bounds, false)), { type: "text", x: through.x + 4, y: through.y - 3, text: name, anchor: "start" }];
      });
    }
    case "fibtime": {
      if (!b) return [];
      const span = b.x - a.x;
      return TIME_ZONES.flatMap((zone): Mark[] => {
        const x = a.x + span * zone;
        if (x < -1 || x > bounds.width + 1) return [];
        return [line({ x, y: 0 }, { x, y: bounds.height }), { type: "text", x: x + 4, y: bounds.height - 6, text: String(zone), anchor: "start" }];
      });
    }
    case "circle": {
      if (!b) return [];
      const radius = Math.hypot(b.x - a.x, b.y - a.y);
      return [{ type: "ellipse", cx: a.x, cy: a.y, rx: radius, ry: radius }];
    }
    case "ellipse": return b ? [{ type: "ellipse", cx: (a.x + b.x) / 2, cy: (a.y + b.y) / 2, rx: Math.abs(b.x - a.x) / 2, ry: Math.abs(b.y - a.y) / 2 }] : [];
    case "triangle": {
      if (!b) return [];
      return c ? [{ type: "path", points: [a, b, c], closed: true }] : [line(a, b)];
    }
    case "pricerange":
    case "daterange":
    case "range": {
      if (!b) return [];
      const tone: Tone = shape.kind === "daterange" ? "plain" : b.y <= a.y ? "up" : "down";
      const r = normalizeRect(a, b);
      const middle = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
      const guides: Mark[] = [];
      if (shape.kind !== "daterange") guides.push(line({ x: middle.x, y: a.y }, { x: middle.x, y: b.y }, { dashed: true }), ...arrowHead({ x: middle.x, y: a.y }, { x: middle.x, y: b.y }, 8));
      if (shape.kind !== "pricerange") guides.push(line({ x: a.x, y: middle.y }, { x: b.x, y: middle.y }, { dashed: true }), ...arrowHead({ x: a.x, y: middle.y }, { x: b.x, y: middle.y }, 8));
      return [
        { type: "rect", ...r, tone },
        ...guides,
        ...words(shape.labels?.[0], { x: middle.x, y: b.y <= a.y ? r.y - 6 : r.y + r.height + 14 }, "middle", tone),
      ];
    }
    case "callout": return b ? [line(a, b), ...arrowHead(b, a, 8), ...boxed(shape.text, b)] : [];
    case "pricelabel": return [line(a, { x: a.x + 14, y: a.y - 14 }), ...boxed(shape.labels?.[0], { x: a.x + 14, y: a.y - 14 })];
    case "text": return [{ type: "text", x: a.x, y: a.y, text: shape.text ?? "", anchor: "start", big: true }];
    case "stamp": return [{ type: "text", x: a.x, y: a.y + 8, text: shape.text ?? "", anchor: "middle", big: true }];
    case "measure": {
      if (!b) return [];
      const tone: Tone = b.y <= a.y ? "up" : "down";
      const r = normalizeRect(a, b);
      return [
        { type: "rect", ...r, tone },
        line({ x: r.x, y: (a.y + b.y) / 2 }, { x: r.x + r.width, y: (a.y + b.y) / 2 }, { dashed: true }),
        ...words(shape.labels?.[0], { x: r.x + r.width / 2, y: b.y <= a.y ? r.y - 6 : r.y + r.height + 14 }, "middle", tone),
      ];
    }
  }
}

function words(text: string | undefined, at: Pt, anchor: "start" | "middle" | "end", tone: Tone = "plain"): Mark[] {
  return text ? [{ type: "text", x: at.x, y: at.y, text, anchor, tone }] : [];
}

function hitMark(mark: Mark, p: Pt, tolerance: number): boolean {
  switch (mark.type) {
    case "line": return distanceToSegment(p, { x: mark.x1, y: mark.y1 }, { x: mark.x2, y: mark.y2 }) <= tolerance;
    case "rect": return p.x >= mark.x - tolerance && p.x <= mark.x + mark.width + tolerance && p.y >= mark.y - tolerance && p.y <= mark.y + mark.height + tolerance;
    case "ellipse": {
      const rx = mark.rx + tolerance;
      const ry = mark.ry + tolerance;
      return ((p.x - mark.cx) / rx) ** 2 + ((p.y - mark.cy) / ry) ** 2 <= 1;
    }
    case "path": {
      const points = mark.closed ? [...mark.points, mark.points[0]] : mark.points;
      return points.some((point, i) => i > 0 && distanceToSegment(p, points[i - 1], point) <= tolerance);
    }
    case "text": {
      const height = mark.big ? 22 : 14;
      const width = Math.max(height, [...mark.text].length * (mark.big ? 9 : 6.5));
      const left = mark.anchor === "middle" ? mark.x - width / 2 : mark.anchor === "end" ? mark.x - width : mark.x;
      return p.x >= left - tolerance && p.x <= left + width + tolerance && p.y >= mark.y - height - tolerance && p.y <= mark.y + tolerance;
    }
  }
}

/** The dots a selected drawing can be reshaped by. A position: entry, target, stop, right edge. */
export function handlesOf(shape: Shape): Pt[] {
  if (shape.kind === "trend" || shape.kind === "rect") return "a" in shape ? [shape.a, shape.b] : [];
  if (!isPointShape(shape) || shape.kind === "brush" || shape.kind === "highlighter" || shape.kind === "measure") return [];
  if (shape.kind === "long" || shape.kind === "short") {
    const [entry, target, stop] = shape.pts;
    return [entry, { x: entry.x, y: target.y }, { x: entry.x, y: stop.y }, { x: target.x, y: entry.y }];
  }
  return shape.pts;
}

const MIN_WIDTH = 24;

/** The shape with one dot dragged to `p`. A position keeps its target on the winning side and its stop on the other. */
export function reshape(shape: Shape, index: number, p: Pt): Shape {
  if ((shape.kind === "trend" || shape.kind === "rect") && "a" in shape) return { ...shape, [index === 0 ? "a" : "b"]: p };
  if (!isPointShape(shape)) return shape;
  if (shape.kind !== "long" && shape.kind !== "short") return { ...shape, pts: shape.pts.map((q, i) => (i === index ? p : q)) };
  const [entry, target, stop] = shape.pts;
  const up = shape.kind === "long" ? -1 : 1; // the screen direction of the target
  const beyond = (y: number, direction: number) => (direction < 0 ? Math.min(y, entry.y - 2) : Math.max(y, entry.y + 2));
  if (index === 1) return { ...shape, pts: [entry, { x: target.x, y: beyond(p.y, up) }, stop] };
  if (index === 2) return { ...shape, pts: [entry, target, { x: stop.x, y: beyond(p.y, -up) }] };
  if (index === 3) {
    const x = Math.max(p.x, entry.x + MIN_WIDTH);
    return { ...shape, pts: [entry, { x, y: target.y }, { x, y: stop.y }] };
  }
  const y = clamp(p.y, Math.min(target.y, stop.y) + 2, Math.max(target.y, stop.y) - 2);
  return { ...shape, pts: [{ x: Math.min(p.x, target.x - MIN_WIDTH), y }, target, stop] };
}

export type Primitive =
  | { type: "line"; x1: number; y1: number; x2: number; y2: number }
  | { type: "rect"; x: number; y: number; width: number; height: number };

export const HIT_TOLERANCE = 6;
export const MAGNET_REACH = 30;

/** The magnet: the nearest of a candle's open, high, low and close (`ys`, at column `x`), when one is within reach. */
export function snapPoint(p: Pt, x: number, ys: number[], reach = MAGNET_REACH): Pt {
  const near = ys.reduce<number | null>((best, y) => (best === null || Math.abs(y - p.y) < Math.abs(best - p.y) ? y : best), null);
  return near !== null && Math.abs(near - p.y) <= reach ? { x, y: near } : p;
}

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
export function hitTest(shape: Shape, p: Pt, tolerance = HIT_TOLERANCE, bounds: Bounds = { width: 4000, height: 4000 }): boolean {
  if (isPointShape(shape)) return marksOf(shape, bounds).some((mark) => hitMark(mark, p, tolerance));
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
export function pickShape<T extends { shape: Shape }>(items: T[], p: Pt, tolerance = HIT_TOLERANCE, bounds?: Bounds): T | null {
  for (let i = items.length - 1; i >= 0; i -= 1) {
    const item = items[i];
    if (item && hitTest(item.shape, p, tolerance, bounds)) return item;
  }
  return null;
}

export function clamp(value: number, low: number, high: number): number {
  return Math.min(high, Math.max(low, value));
}

export function clampPoint(p: Pt, bounds: Bounds): Pt {
  return { x: clamp(p.x, 0, bounds.width), y: clamp(p.y, 0, bounds.height) };
}

function extent(shape: Exclude<Shape, PointShape>): { minX: number; maxX: number; minY: number; maxY: number } {
  switch (shape.kind) {
    case "hline": return { minX: 0, maxX: 0, minY: shape.y, maxY: shape.y };
    case "vline": return { minX: shape.x, maxX: shape.x, minY: 0, maxY: 0 };
    default: return { minX: Math.min(shape.a.x, shape.b.x), maxX: Math.max(shape.a.x, shape.b.x), minY: Math.min(shape.a.y, shape.b.y), maxY: Math.max(shape.a.y, shape.b.y) };
  }
}

/** Moves a shape without deforming it; the move stops where the shape would leave the bounds. */
export function translateShape(shape: Shape, dx: number, dy: number, bounds: Bounds): Shape {
  // A point drawing may run past the edges (into future bars), so it moves freely.
  if (isPointShape(shape)) {
    return { ...shape, pts: shape.pts.map((p) => ({ x: p.x + dx, y: p.y + dy })), rows: shape.rows?.map((r) => ({ ...r, y: r.y + dy })) };
  }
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
export function toPrimitive(shape: Exclude<Shape, PointShape>, bounds: Bounds, maxX?: number): Primitive | null {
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

/** A price read off the chart as a string, at most 5 decimals (a currency pair's) and at least 2. */
export function priceString(value: number): string {
  const text = value.toFixed(5).replace(/0+$/, "");
  const [whole = "0", frac = ""] = text.split(".");
  return `${whole}.${frac.padEnd(2, "0")}`;
}
