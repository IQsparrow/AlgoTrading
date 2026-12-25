import { firstFrom, largestMark, marksIn, niceSeconds, niceStep, raster, xOf, yOf, type HeatStore, type HeatView, type Raster, type Rgb } from "./flowHeatmap";
import { istClock } from "./orderflow";

/** Room for the price labels on the right and the times below, in CSS pixels. */
export const AXIS = { right: 68, bottom: 22 };
const MAX_RADIUS = 14;

export type Palette = "amber" | "grey";
export type TradeMarks = "all" | "large" | "off";

export interface Colours {
  empty: string; surface: string; line: string; text: string; muted: string; up: string; down: string; amber: string; font: string;
}

/** The theme's own colours, so the chart follows light and dark. */
export function readColours(): Colours {
  const style = getComputedStyle(document.documentElement);
  const of = (name: string, fallback: string) => style.getPropertyValue(name).trim() || fallback;
  return {
    empty: of("--chart", "#101011"), surface: of("--surface", "#151516"), line: of("--line-strong", "#444444"), text: of("--text", "#f3f3f1"), muted: of("--muted", "#a6a6ab"),
    up: of("--up", "#4fd1a1"), down: of("--down", "#ff8a7a"), amber: of("--wait", "#e8b954"), font: of("--font-mono", "monospace"),
  };
}

export function rgbOf(hex: string): Rgb {
  const n = Number.parseInt(hex.replace("#", ""), 16);
  return Number.isNaN(n) ? [128, 128, 128] : [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

/** From "nothing rests here" to the top of the scale: one hue that only gets stronger. */
export const stopsOf = (palette: Palette, c: Colours): Rgb[] => [rgbOf(c.empty), rgbOf(palette === "amber" ? c.amber : c.muted), rgbOf(c.text)];

/** Drawn over the cells and under the pointer's lines, inside the plot of `w` by `h`. */
export type Overlay = (ctx: CanvasRenderingContext2D, scene: Pick<Scene, "store" | "view" | "colours">, w: number, h: number) => void;

export interface Scene {
  store: HeatStore;
  view: HeatView;
  /** Size of the whole canvas in CSS pixels. */
  width: number;
  height: number;
  colours: Colours;
  table: Uint32Array;
  /** The colours of the asks, when they have their own. */
  asks?: Uint32Array;
  overlay?: Overlay;
  marks: TradeMarks;
  /** Pointer position in the plot, or null. */
  pointer: { x: number; y: number } | null;
  best: [number, number] | null;
  priceText: (tick: number) => string;
}

/** Keeps the last picture of the cells, so moving the pointer does not compute it again. */
export class HeatPainter {
  private tops = new Map<number, number>();
  private topsOf: HeatStore | null = null;
  private topsAt = 0;
  private readonly buffer = document.createElement("canvas");
  private made: { key: string; table: Uint32Array; asks?: Uint32Array; raster: Raster } | null = null;
  private hatch: { pattern: CanvasPattern | null; colour: string } | null = null;

  private cells(scene: Scene, w: number, h: number): Raster {
    const { store, view, table, asks } = scene;
    const key = [store.version, store.row, view.right, view.span, view.mid, view.height, w, h].join();
    if (this.made !== null && this.made.key === key && this.made.table === table && this.made.asks === asks) return this.made.raster;
    const made = raster(store, view, w, h, table, asks);
    if (this.buffer.width !== made.cols) this.buffer.width = made.cols;
    if (this.buffer.height !== made.rows) this.buffer.height = made.rows;
    const bytes = new Uint8ClampedArray(made.pixels.buffer as ArrayBuffer);
    this.buffer.getContext("2d")?.putImageData(new ImageData(bytes, made.cols, made.rows), 0, 0);
    this.made = { key, table, asks, raster: made };
    return made;
  }

  /** Unknown areas: diagonal lines, so they never look like an empty price. */
  private unknown(ctx: CanvasRenderingContext2D, colour: string): CanvasPattern | string {
    if (this.hatch === null || this.hatch.colour !== colour) {
      const tile = document.createElement("canvas");
      tile.width = tile.height = 8;
      const t = tile.getContext("2d");
      if (t !== null) {
        t.strokeStyle = colour;
        t.beginPath();
        for (const x of [-8, 0, 8]) { t.moveTo(x, 8); t.lineTo(x + 8, 0); }
        t.stroke();
      }
      this.hatch = { pattern: ctx.createPattern(tile, "repeat"), colour };
    }
    return this.hatch.pattern ?? colour;
  }

  draw(ctx: CanvasRenderingContext2D, scene: Scene): void {
    const { view, colours: c } = scene;
    const w = scene.width - AXIS.right;
    const h = scene.height - AXIS.bottom;
    if (w < 20 || h < 20) return;
    ctx.fillStyle = c.empty;
    ctx.fillRect(0, 0, scene.width, scene.height);
    const newest = scene.store.last;
    if (newest === null) return; // without a price there is no axis to draw either
    ctx.save();
    ctx.beginPath();
    ctx.rect(0, 0, w, h);
    ctx.clip();
    ctx.fillStyle = c.surface;
    ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = this.unknown(ctx, c.line);
    ctx.fillRect(0, 0, w, h);

    const now = xOf(view, newest.t + 1000, w); // what is still to come is neither known nor missing
    ctx.fillStyle = c.empty;
    ctx.fillRect(now, 0, Math.max(0, w - now), h);

    const cells = this.cells(scene, w, h);
    ctx.imageSmoothingEnabled = false;
    const x0 = xOf(view, cells.left, w);
    const y0 = yOf(view, cells.top, h);
    const x1 = xOf(view, cells.left + cells.cols * cells.colMs, w);
    const y1 = yOf(view, cells.top - cells.rows * cells.rowTicks, h);
    ctx.drawImage(this.buffer, x0, y0, x1 - x0, y1 - y0);
    this.bestPrices(ctx, scene, w, h);
    if (scene.marks !== "off") this.trades(ctx, scene, w, h);
    scene.overlay?.(ctx, scene, w, h);
    if (scene.pointer !== null) {
      ctx.strokeStyle = c.muted;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(Math.round(scene.pointer.x) + 0.5, 0);
      ctx.lineTo(Math.round(scene.pointer.x) + 0.5, h);
      ctx.moveTo(0, Math.round(scene.pointer.y) + 0.5);
      ctx.lineTo(w, Math.round(scene.pointer.y) + 0.5);
      ctx.stroke();
    }
    ctx.restore();
    this.axes(ctx, scene, w, h);
  }

  /** Best bid and best ask at the end of each second, as two thin steps; broken where a second is unknown. */
  private bestPrices(ctx: CanvasRenderingContext2D, { store, view, colours }: Scene, w: number, h: number): void {
    ctx.strokeStyle = colours.text;
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (const [key, edge] of [["bid", -0.5], ["ask", 0.5]] as const) {
      let before = -1;
      for (let i = Math.max(0, firstFrom(store.columns, view.right - view.span * 1000) - 1); i < store.columns.length; i += 1) {
        const column = store.columns[i];
        if (column.t > view.right) break;
        const y = yOf(view, column[key] + edge, h);
        const x = xOf(view, column.t, w);
        if (column.t - before === 1000) ctx.lineTo(x, y);
        else ctx.moveTo(x, y);
        ctx.lineTo(xOf(view, column.t + 1000, w), y);
        before = column.t;
      }
    }
    ctx.stroke();
  }

  /** The size drawn largest: the strongest 1% of the marks loaded reach it, whatever part of them is in view. */
  private top(store: HeatStore, seconds: number): number {
    const at = store.last?.t ?? 0;
    if (this.topsOf !== store || this.topsAt !== at) { this.tops.clear(); this.topsOf = store; this.topsAt = at; }
    let top = this.tops.get(seconds);
    if (top === undefined) { top = largestMark(store, seconds); this.tops.set(seconds, top); }
    return top;
  }

  private trades(ctx: CanvasRenderingContext2D, { store, view, colours, marks: which }: Scene, w: number, h: number): void {
    const { marks, seconds } = marksIn(store, view, w);
    const top = this.top(store, seconds);
    ctx.strokeStyle = colours.empty; // a ring keeps neighbours and bright cells apart
    ctx.lineWidth = 1;
    marks.sort((a, b) => b.buy + b.sell - a.buy - a.sell); // small ones last, so that none is hidden
    for (const mark of marks) {
      const qty = mark.buy + mark.sell;
      if (which === "large" && qty < top / 4) break;
      const x = xOf(view, mark.t + seconds * 500, w);
      const y = yOf(view, (mark.row + 0.5) * store.row - 0.5, h);
      const radius = Math.max(1.5, Math.min(1, Math.sqrt(qty / top)) * MAX_RADIUS);
      ctx.beginPath(); // one shape each: a single shape of thousands of circles is very slow to fill
      ctx.arc(x, y, radius, 0, Math.PI * 2);
      ctx.fillStyle = mark.buy >= mark.sell ? colours.up : colours.down;
      ctx.fill();
      ctx.stroke();
      const share = Math.min(mark.buy, mark.sell) / qty;
      if (share > 0) { // the smaller side takes its share of the circle
        ctx.beginPath();
        ctx.moveTo(x, y);
        ctx.arc(x, y, radius, -Math.PI / 2, (share * 2 - 0.5) * Math.PI);
        ctx.fillStyle = mark.buy >= mark.sell ? colours.down : colours.up;
        ctx.fill();
      }
    }
  }

  private axes(ctx: CanvasRenderingContext2D, scene: Scene, w: number, h: number): void {
    const { view, colours: c, best } = scene;
    drawPrices(ctx, view, w, h, c, scene.priceText, best === null ? null : (best[0] + best[1]) / 2);
    ctx.fillStyle = c.muted;
    ctx.beginPath();
    ctx.textAlign = "center";
    const seconds = niceSeconds(view.span / Math.max(1, w / 84)) * 1000;
    for (let t = Math.ceil((view.right - view.span * 1000) / seconds) * seconds; t <= view.right; t += seconds) {
      const x = xOf(view, t, w);
      if (x < 30 || x > w - 26) continue;
      ctx.moveTo(x, h);
      ctx.lineTo(x, h + 4);
      ctx.fillText(istClock(new Date(t).toISOString(), seconds < 60_000), x, h + 13);
    }
    ctx.stroke();
  }
}

/** The price labels right of a plot, with a tag at the price of now. */
export function drawPrices(
  ctx: CanvasRenderingContext2D, view: { mid: number; height: number }, w: number, h: number, c: Colours, priceText: (tick: number) => string, now: number | null,
): void {
  ctx.font = `11px ${c.font}`;
  ctx.fillStyle = c.muted;
  ctx.strokeStyle = c.line;
  ctx.lineWidth = 1;
  ctx.textBaseline = "middle";
  ctx.textAlign = "left";
  const tag = now === null ? null : yOf(view, now, h);
  const shown = tag !== null && tag >= 0 && tag <= h;
  ctx.beginPath();
  const step = Math.max(1, niceStep(view.height / (h / 44)));
  for (let tick = Math.ceil((view.mid - view.height / 2) / step) * step; tick <= view.mid + view.height / 2; tick += step) {
    const y = yOf(view, tick, h);
    if (y < 8 || y > h - 8 || (shown && Math.abs(y - tag) < 16)) continue;
    ctx.moveTo(w, y);
    ctx.lineTo(w + 4, y);
    ctx.fillText(priceText(tick), w + 7, y);
  }
  ctx.stroke();
  if (!shown || now === null) return;
  ctx.fillStyle = c.text;
  ctx.fillRect(w + 1, tag - 9, AXIS.right - 1, 18);
  ctx.fillStyle = c.empty;
  ctx.fillText(priceText(Math.round(now)), w + 7, tag);
}
