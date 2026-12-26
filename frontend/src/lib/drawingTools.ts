/* The drawing tools of the chart rail (docs/16 section 11): what each is called, how it is placed, and the
 * words written next to a drawing. Numbers here are for reading off a chart; no order or money uses them. */
import type { Bar } from "./candles";
import { priceString } from "./drawingGeometry";
import type { AnchorPoint, DrawingColor, DrawingDash, DrawingTool, PointDrawing } from "./drawingsStore";

/** `click` places it at once, `drag` needs a press and release, `points` takes one click per point, `free` follows the pointer. */
export type Gesture = "none" | "click" | "drag" | "points" | "free";

export const TOOL_INFO: Record<DrawingTool, { label: string; hint: string; gesture: Gesture }> = {
  select: { label: "Select and move", hint: "Click a drawing to select it; drag it, or drag one of its dots.", gesture: "none" },
  trend: { label: "Trend line", hint: "Drag on the chart from the first point to the second.", gesture: "drag" },
  ray: { label: "Ray", hint: "Drag from the start point towards where the line should go on.", gesture: "drag" },
  extended: { label: "Extended line", hint: "Drag across two points; the line runs on both ways.", gesture: "drag" },
  hline: { label: "Horizontal price line", hint: "Click the chart to place a horizontal price line.", gesture: "click" },
  hray: { label: "Horizontal ray", hint: "Click where the level starts; it runs to the right.", gesture: "click" },
  vline: { label: "Vertical time line", hint: "Click the chart to place a vertical time line.", gesture: "click" },
  channel: { label: "Parallel channel", hint: "Click the two ends of one side, then a point on the other side.", gesture: "points" },
  fib: { label: "Fibonacci retracement", hint: "Drag from the start of the move to its end.", gesture: "drag" },
  fibext: { label: "Fibonacci extension", hint: "Click the start of the move, its end, then the end of the pull back.", gesture: "points" },
  xabcd: { label: "XABCD pattern", hint: "Click the five points X, A, B, C and D.", gesture: "points" },
  abcd: { label: "ABCD pattern", hint: "Click the four points A, B, C and D.", gesture: "points" },
  shoulders: { label: "Head and shoulders", hint: "Click seven points: start, left shoulder, neck, head, neck, right shoulder, end.", gesture: "points" },
  long: { label: "Long position", hint: "Click the entry price; then drag the dots to set target and stop.", gesture: "click" },
  short: { label: "Short position", hint: "Click the entry price; then drag the dots to set target and stop.", gesture: "click" },
  brush: { label: "Brush", hint: "Press and drag to draw freely.", gesture: "free" },
  highlighter: { label: "Highlighter", hint: "Press and drag to mark an area with a wide see-through stroke.", gesture: "free" },
  rect: { label: "Rectangle", hint: "Drag on the chart across the corners of the rectangle.", gesture: "drag" },
  circle: { label: "Circle", hint: "Drag from the centre out to the edge.", gesture: "drag" },
  ellipse: { label: "Ellipse", hint: "Drag across the box the ellipse fills.", gesture: "drag" },
  triangle: { label: "Triangle", hint: "Click the three corners.", gesture: "points" },
  polyline: { label: "Path", hint: "Click each corner; double-click, or click the last point again, to finish.", gesture: "points" },
  arrow: { label: "Arrow", hint: "Drag from the tail to the head.", gesture: "drag" },
  info: { label: "Info line", hint: "Drag across two points to read the price change, percent, bars and time on the line.", gesture: "drag" },
  angle: { label: "Trend angle", hint: "Drag across two points to read the angle of the line on the screen.", gesture: "drag" },
  cross: { label: "Cross line", hint: "Click to place a price line and a time line through one point.", gesture: "click" },
  pitchfork: { label: "Pitchfork", hint: "Click the pivot, then the two ends of the swing.", gesture: "points" },
  fibfan: { label: "Fibonacci fan", hint: "Drag from the start of the move to its end.", gesture: "drag" },
  fibtime: { label: "Fibonacci time zones", hint: "Drag across one span of time; the lines repeat it at Fibonacci counts.", gesture: "drag" },
  gannfan: { label: "Gann fan", hint: "Drag from the pivot to the point the 1/1 line passes through.", gesture: "drag" },
  pricerange: { label: "Price range", hint: "Drag between two prices to keep the change and percent on the chart.", gesture: "drag" },
  daterange: { label: "Date range", hint: "Drag between two times to keep the bars and time on the chart.", gesture: "drag" },
  range: { label: "Date and price range", hint: "Drag a box to keep the price change, percent, bars and time on the chart.", gesture: "drag" },
  callout: { label: "Callout", hint: "Drag from the point to where the words go, type, then press Enter.", gesture: "drag" },
  pricelabel: { label: "Price label", hint: "Click to pin the price of a point.", gesture: "click" },
  text: { label: "Text", hint: "Click the chart, type, then press Enter.", gesture: "click" },
  stamp: { label: "Symbol", hint: "Click the chart to place the symbol.", gesture: "click" },
  measure: { label: "Measure", hint: "Drag to read the price change, percent, bars and time. Nothing is saved.", gesture: "drag" },
  zoom: { label: "Zoom in", hint: "Drag across the bars to fill the chart with them. Double-click the time scale to reset.", gesture: "drag" },
};

/** The rail, top to bottom. A group with more than one tool opens a menu. */
export const TOOL_GROUPS: { id: string; label: string; tools: DrawingTool[] }[] = [
  { id: "cursor", label: "Cursor", tools: ["select"] },
  { id: "lines", label: "Line tools", tools: ["trend", "ray", "info", "extended", "angle", "hline", "hray", "vline", "cross", "arrow", "channel", "pitchfork"] },
  { id: "fib", label: "Fibonacci and Gann tools", tools: ["fib", "fibext", "fibfan", "fibtime", "gannfan"] },
  { id: "patterns", label: "Pattern tools", tools: ["xabcd", "abcd", "shoulders"] },
  { id: "positions", label: "Position and range tools", tools: ["long", "short", "pricerange", "daterange", "range"] },
  { id: "shapes", label: "Brush and shapes", tools: ["brush", "highlighter", "rect", "circle", "ellipse", "triangle", "polyline"] },
  { id: "text", label: "Text and notes", tools: ["text", "callout", "pricelabel"] },
  { id: "stamps", label: "Symbols", tools: ["stamp"] },
  { id: "measure", label: "Measure", tools: ["measure"] },
  { id: "zoom", label: "Zoom in", tools: ["zoom"] },
];

/** What a colour, a width and a line style are called in the style bar. */
export const COLOR_TEXT: Record<DrawingColor, string> = { default: "Default", muted: "Grey", up: "Green", down: "Red", wait: "Amber" };
export const DASH_TEXT: Record<DrawingDash, string> = { solid: "Solid", dashed: "Dashed", dotted: "Dotted" };

export const STAMPS = ["▲", "▼", "★", "✓", "✕", "⚑", "⚠", "🚀", "🔥", "🎯"];

export const FIB_RATIOS = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];
export const EXTENSION_RATIOS = [0, 0.618, 1, 1.272, 1.618, 2];

export const PATTERN_LETTERS: Partial<Record<PointDrawing["kind"], string[]>> = {
  xabcd: ["X", "A", "B", "C", "D"],
  abcd: ["A", "B", "C", "D"],
  shoulders: ["", "Left shoulder", "", "Head", "", "Right shoulder", ""],
};

const value = (p: AnchorPoint): number => Number(p.price);
/** A price for reading: two decimals, five for prices as small as a currency pair's. `like` is the price it belongs to. */
export const shownPrice = (n: number, like: number = n): string => n.toFixed(Math.abs(like) < 50 ? 5 : 2);
const signed = (n: number, like: number): string => `${n >= 0 ? "+" : "−"}${shownPrice(Math.abs(n), like)}`;
const percent = (change: number, base: number): string => (base === 0 ? "" : `${change >= 0 ? "+" : "−"}${Math.abs((change / base) * 100).toFixed(2)}%`);

/** Fibonacci levels: a retracement runs back from the second point (0) to the first (1); an extension projects the first move from the third point. */
export function fibLevels(d: PointDrawing): { price: string; label: string }[] {
  const [a, b, c] = d.points.map(value);
  const ratios = d.kind === "fibext" ? EXTENSION_RATIOS : FIB_RATIOS;
  return ratios.map((r) => {
    const price = priceString(d.kind === "fibext" ? c + (b - a) * r : b + (a - b) * r);
    return { price, label: `${r} (${shownPrice(Number(price))})` };
  });
}

/**
 * What became of a position drawn on the chart: the first later bar that touched the stop or the target,
 * otherwise where the last bar stands. A bar that touched both counts as the stop. Only loaded bars are
 * read, so a replay never looks ahead.
 */
export function positionOutcome(d: PointDrawing, bars: Bar[]): string {
  const long = d.kind === "long";
  const [entry, target, stop] = d.points.map(value);
  const after = bars.filter((bar) => (bar.time as number) > d.points[0].time);
  for (const bar of after) {
    if (long ? bar.low <= stop : bar.high >= stop) return "stop hit";
    if (long ? bar.high >= target : bar.low <= target) return "target hit";
  }
  const last = after[after.length - 1];
  if (!last) return "not started";
  return `open ${signed(long ? last.close - entry : entry - last.close, entry)}`;
}

/** The words at the entry, the target and the stop of a position. */
export function positionLabels(d: PointDrawing, bars: Bar[]): string[] {
  const long = d.kind === "long";
  const [entry, target, stop] = d.points.map(value);
  const reward = long ? target - entry : entry - target;
  const risk = long ? entry - stop : stop - entry;
  const ratio = risk > 0 ? (reward / risk).toFixed(2) : "--";
  return [
    `${long ? "Long" : "Short"} ${shownPrice(entry)} · R:R ${ratio} · ${positionOutcome(d, bars)}`,
    `Target ${shownPrice(target, entry)} · ${signed(reward, entry)} (${percent(reward, entry)})`,
    `Stop ${shownPrice(stop, entry)} · ${signed(-risk, entry)} (${percent(-risk, entry)})`,
  ];
}

/** Price change and percent between two points. */
export function priceRangeLabel(a: AnchorPoint, b: AnchorPoint): string {
  const change = value(b) - value(a);
  return `${signed(change, value(a))} (${percent(change, value(a))})`;
}

/** Bars and time between two points. */
export function dateRangeLabel(a: AnchorPoint, b: AnchorPoint, bars: Bar[]): string {
  const low = Math.min(a.time, b.time);
  const high = Math.max(a.time, b.time);
  const count = bars.filter((bar) => (bar.time as number) > low && (bar.time as number) <= high).length;
  return `${count} bar${count === 1 ? "" : "s"} · ${spanText(b.time - a.time)}`;
}

/** Seconds as the two largest units, for example "2d 4h" or "35m". */
export function spanText(seconds: number): string {
  let left = Math.abs(Math.round(seconds));
  const parts: string[] = [];
  for (const [size, name] of [[86400, "d"], [3600, "h"], [60, "m"], [1, "s"]] as const) {
    const count = Math.floor(left / size);
    left -= count * size;
    if (count > 0) parts.push(`${count}${name}`);
    if (parts.length === 2) break;
  }
  return parts.join(" ") || "0s";
}

/** Price change, percent, bars and time between the two points of a measurement. */
export function measureLabel(a: AnchorPoint, b: AnchorPoint, bars: Bar[]): string {
  return `${priceRangeLabel(a, b)} · ${dateRangeLabel(a, b, bars)}`;
}

/** The retracement ratios of a harmonic pattern, one per leg after the first: this leg's size against the one before. */
export function legRatios(points: AnchorPoint[]): string[] {
  const out: string[] = [];
  for (let i = 2; i < points.length; i += 1) {
    const previous = Math.abs(value(points[i - 1]) - value(points[i - 2]));
    out.push(previous === 0 ? "" : (Math.abs(value(points[i]) - value(points[i - 1])) / previous).toFixed(3));
  }
  return out;
}
