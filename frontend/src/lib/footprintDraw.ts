import { drawPrices, AXIS, type Colours } from "./flowHeatmapDraw";
import { xOf, yOf, type HeatView } from "./flowHeatmap";
import { shortQty, signedQty, standsOut, type FootBar, type FootStore, type ImbalanceKind } from "./footprint";
import { istClock } from "./orderflow";

/** Room for the prices on the right, and for volume, delta and time below. */
export const FOOT_AXIS = { right: AXIS.right, bottom: 58 };

export type FootKind = "bidask" | "volume" | "delta";

export interface FootScene {
  store: FootStore;
  view: HeatView;
  width: number;
  height: number;
  colours: Colours;
  kind: FootKind;
  imbalance: ImbalanceKind;
  step: number;
  pointer: { x: number; y: number } | null;
  /** The bar whose rows are listed as text. */
  picked: number | null;
  priceText: (tick: number) => string;
}

const GAP = 6; // between bars
const CANDLE = 6;
/** Below these sizes a number could not be read, so only the colours are drawn. */
const TEXT = { width: { bidask: 74, volume: 44, delta: 48 }, height: 11 };

export function drawFootprint(ctx: CanvasRenderingContext2D, scene: FootScene): void {
  const { store, view, colours: c } = scene;
  const w = scene.width - FOOT_AXIS.right;
  const h = scene.height - FOOT_AXIS.bottom;
  if (w < 20 || h < 20) return;
  ctx.fillStyle = c.empty;
  ctx.fillRect(0, 0, scene.width, scene.height);
  if (store.price === null) return; // without a trade there is no price to draw an axis for

  const wide = (w * store.intervalMs) / (view.span * 1000);
  const seen = store.bars.filter((bar) => { const x = xOf(view, bar.t, w); return x < w && x + wide > 0; });
  ctx.save();
  ctx.beginPath();
  ctx.rect(0, 0, w, scene.height);
  ctx.clip();
  const top = largest(seen, scene.kind);
  const shownPicked = seen.length > 1 ? scene.picked : null;
  let labelled = -Infinity;
  for (const bar of seen) {
    const x = xOf(view, bar.t, w);
    if (!bar.complete) tint(ctx, c.amber, 0.09, x, 0, wide, h);
    ctx.save();
    ctx.beginPath();
    ctx.rect(x, 0, wide, h);
    ctx.clip();
    drawBar(ctx, scene, bar, x, wide, h, top);
    ctx.restore();
    if (bar.t === shownPicked) {
      ctx.strokeStyle = c.muted;
      ctx.lineWidth = 1;
      ctx.strokeRect(x + 1.5, 0.5, Math.max(1, wide - 3), scene.height - 1);
    }
    labelled = drawFoot(ctx, scene, bar, x, wide, h, labelled);
  }
  if (scene.pointer !== null) {
    const y = Math.round(scene.pointer.y) + 0.5;
    ctx.strokeStyle = c.muted;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(w, y);
    ctx.stroke();
  }
  ctx.strokeStyle = c.line;
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(0, h + 0.5);
  ctx.lineTo(w, h + 0.5);
  ctx.stroke();
  ctx.restore();

  drawPrices(ctx, view, w, h, c, scene.priceText, store.price);
  ctx.fillStyle = c.muted;
  ctx.font = `11px ${c.font}`;
  ctx.textAlign = "left";
  ctx.fillText("Volume", w + 7, h + 12);
  ctx.fillText("Delta", w + 7, h + 28);
  ctx.fillText("IST", w + 7, h + 46);
}

/** What the strongest cell in view holds, for the shades and bars. */
function largest(bars: FootBar[], kind: FootKind): number {
  let top = 1;
  for (const bar of bars) for (const [, buy, sell] of bar.rows) top = Math.max(top, kind === "delta" ? Math.abs(buy - sell) : kind === "volume" ? buy + sell : Math.max(buy, sell));
  return top;
}

function tint(ctx: CanvasRenderingContext2D, colour: string, alpha: number, x: number, y: number, w: number, h: number): void {
  ctx.globalAlpha = alpha;
  ctx.fillStyle = colour;
  ctx.fillRect(x, y, w, h);
  ctx.globalAlpha = 1;
}

function drawBar(ctx: CanvasRenderingContext2D, scene: FootScene, bar: FootBar, x: number, wide: number, h: number, top: number): void {
  const { store: { size }, view, colours: c, kind, step } = scene;
  if (bar.open === null || bar.close === null || bar.high === null || bar.low === null) return;
  const above = yOf(view, bar.low - 0.5, h) < 0;
  if (above || yOf(view, bar.high + 0.5, h) > h) { // traded outside the prices shown: point there, or the bar looks empty
    ctx.fillStyle = c.muted;
    ctx.font = `12px ${c.font}`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(above ? "▲" : "▼", x + wide / 2, above ? 12 : h - 12);
    return;
  }
  const up = bar.close >= bar.open;
  const roomy = wide >= 24;
  const left = x + (roomy ? GAP / 2 + CANDLE + 4 : 1);
  const right = x + wide - (roomy ? GAP / 2 : 1);
  const width = Math.max(1, right - left);
  if (roomy) { // a thin candle beside the numbers
    const at = x + GAP / 2 + CANDLE / 2;
    ctx.strokeStyle = ctx.fillStyle = up ? c.up : c.down;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(at, yOf(view, bar.high + 0.5, h));
    ctx.lineTo(at, yOf(view, bar.low - 0.5, h));
    ctx.stroke();
    const [a, b] = [yOf(view, Math.max(bar.open, bar.close) + 0.5, h), yOf(view, Math.min(bar.open, bar.close) - 0.5, h)];
    ctx.fillRect(at - CANDLE / 2, a, CANDLE, Math.max(1, b - a));
  }
  const tall = (h * size) / view.height;
  const text = width >= TEXT.width[kind] && tall >= TEXT.height;
  ctx.font = `${Math.min(12, Math.floor(tall - 2))}px ${c.font}`;
  ctx.textBaseline = "middle";
  const half = left + width / 2;
  for (const [row, buy, sell, marks] of bar.rows) {
    const y = yOf(view, (row + 1) * size - 0.5, h);
    if (y > h || y + tall < 0) continue;
    const high = Math.max(1, tall - (tall > 6 ? 1 : 0));
    const middle = y + high / 2;
    tint(ctx, c.muted, 0.08, left, y, width, high);
    if (kind === "bidask") {
      const out = standsOut(marks, scene.imbalance);
      tint(ctx, c.down, out.stackedSell ? 0.6 : out.sell ? 0.38 : 0.12 * (sell / top), left, y, width / 2, high);
      tint(ctx, c.up, out.stackedBuy ? 0.6 : out.buy ? 0.38 : 0.12 * (buy / top), half, y, width / 2, high);
      if (text) {
        ctx.fillStyle = c.text;
        ctx.textAlign = "right";
        ctx.fillText(shortQty(sell, step), half - 8, middle);
        ctx.textAlign = "left";
        ctx.fillText(shortQty(buy, step), half + 8, middle);
        ctx.fillStyle = c.muted;
        ctx.textAlign = "center";
        ctx.fillText("×", half, middle);
      }
    } else {
      const strength = (kind === "delta" ? Math.abs(buy - sell) : buy + sell) / top;
      if (kind === "delta") tint(ctx, buy >= sell ? c.up : c.down, 0.08 + 0.5 * strength, left, y, width, high);
      else {
        const part = (width * strength * buy) / Math.max(1, buy + sell);
        tint(ctx, c.up, 0.45, left, y, part, high);
        tint(ctx, c.down, 0.45, left + part, y, width * strength - part, high);
      }
      if (text) {
        ctx.fillStyle = c.text;
        ctx.textAlign = "right";
        ctx.fillText(kind === "delta" ? signedQty(buy - sell, step) : shortQty(buy + sell, step), right - 6, middle);
      }
    }
    if (row === bar.poc) {
      ctx.strokeStyle = c.amber;
      ctx.lineWidth = 1.5;
      ctx.strokeRect(left + 0.75, y + 0.75, Math.max(1, width - 1.5), Math.max(1, high - 1.5));
    }
  }
}

/** Volume, delta and start time under a bar. Returns where the last time was written. */
function drawFoot(ctx: CanvasRenderingContext2D, scene: FootScene, bar: FootBar, x: number, wide: number, h: number, labelled: number): number {
  const { colours: c, step } = scene;
  const middle = x + wide / 2;
  ctx.font = `11px ${c.font}`;
  ctx.textBaseline = "middle";
  ctx.textAlign = "center";
  if (wide >= 44) {
    ctx.fillStyle = c.muted;
    ctx.fillText(shortQty(bar.buy + bar.sell, step), middle, h + 12);
    ctx.fillStyle = bar.buy > bar.sell ? c.up : bar.buy < bar.sell ? c.down : c.muted;
    ctx.fillText(signedQty(bar.buy - bar.sell, step), middle, h + 28);
  }
  if (middle - labelled < 48) return labelled;
  ctx.fillStyle = c.muted;
  ctx.fillText(istClock(new Date(bar.t).toISOString(), false), middle, h + 46);
  return middle;
}
