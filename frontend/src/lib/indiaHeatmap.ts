import { firstFrom, xOf, yOf, type HeatStore } from "./flowHeatmap";
import type { Overlay } from "./flowHeatmapDraw";

export interface PriceCandle { t: number; open: number; high: number; low: number; close: number }

/** Candles of `minutes` from the last price known at the end of each second. A price between two seconds is not seen, so a high or low can be missed. */
export function candlesOf(store: HeatStore, minutes: number): PriceCandle[] {
  const length = minutes * 60_000;
  const found: PriceCandle[] = [];
  for (const { t, last } of store.columns) {
    if (last == null) continue;
    const start = Math.floor(t / length) * length;
    const candle = found[found.length - 1];
    if (candle?.t === start) {
      candle.high = Math.max(candle.high, last);
      candle.low = Math.min(candle.low, last);
      candle.close = last;
    } else found.push({ t: start, open: last, high: last, low: last, close: last });
  }
  return found;
}

const STRIP = 4;

/** A strip at the bottom where the contract had been quiet for so long that the book may be old, and candles when `minutes` is not 0. */
export function indiaOverlay(minutes: number): Overlay {
  return (ctx, { store, view, colours }, w, h) => {
    const from = view.right - view.span * 1000;
    ctx.fillStyle = colours.amber;
    for (let i = firstFrom(store.columns, from - 1000); i < store.columns.length && store.columns[i].t < view.right; i += 1) {
      if (!store.columns[i].stale) continue;
      const start = store.columns[i].t;
      while (store.columns[i + 1]?.stale && store.columns[i + 1].t === store.columns[i].t + 1000) i += 1; // one shape for a whole quiet stretch
      const x = xOf(view, start, w);
      ctx.fillRect(x, h - STRIP, xOf(view, store.columns[i].t + 1000, w) - x, STRIP);
    }
    if (minutes === 0) return;
    const length = minutes * 60_000;
    ctx.lineWidth = 1.5;
    for (const candle of candlesOf(store, minutes)) {
      if (candle.t + length < from || candle.t > view.right) continue;
      const left = xOf(view, candle.t, w);
      const width = xOf(view, candle.t + length, w) - left;
      const y = (price: number) => yOf(view, price, h);
      const top = y(Math.max(candle.open, candle.close));
      const bottom = y(Math.min(candle.open, candle.close));
      const middle = left + width / 2;
      ctx.strokeStyle = candle.close >= candle.open ? colours.up : colours.down;
      ctx.beginPath(); // outlines only, so that the quantities stay visible
      ctx.moveTo(middle, y(candle.high));
      ctx.lineTo(middle, top);
      ctx.moveTo(middle, bottom);
      ctx.lineTo(middle, y(candle.low));
      ctx.rect(left + width * 0.15, top, width * 0.7, Math.max(1, bottom - top));
      ctx.stroke();
    }
  };
}
