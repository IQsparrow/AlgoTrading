import { useCallback, useEffect, useRef, useState } from "react";
import type { LinkState } from "../../api/orderflowSocket";
import {
  colourTable, follow, HeatStore, largestRows, openingSpan, readCell, scaleOf, zoom, type CellReading, type HeatPart, type HeatView, type Limits, type RestingRow, type Rgb, type Scale, type ScaleKind,
} from "../../lib/flowHeatmap";
import { AXIS, HeatPainter, readColours, type Colours, type Overlay, type TradeMarks } from "../../lib/flowHeatmapDraw";
import { savePicture } from "../../lib/savePicture";
import { useChartCanvas } from "./useChartCanvas";

const START_SECONDS = 300;
const NOTHING: LinkState = { connected: false, text: "" };
const limitsFor = (row: number, minutes: number): Limits => ({ minSpan: 20, maxSpan: minutes * 66, minHeight: row * 10, maxHeight: row * 800 });

/** How the chart looks. A change loads nothing. Give the same object until something in it changes. */
export interface HeatLook {
  scale: ScaleKind;
  /** Colours from nothing to the most; `asks` when the prices from the best ask up have their own. */
  stops: (colours: Colours) => Rgb[];
  asks?: (colours: Colours) => Rgb[];
  marks: TradeMarks;
  /** Quantities below this are drawn as if nothing rested there. */
  least?: number;
  overlay?: Overlay;
}

export interface HeatShown { scale: Scale; rows: RestingRow[]; seconds: number; at: number }

interface Setup {
  /** Opens the feed for `row` and `minutes`, and gives what closes it. A new function loads everything again. */
  open: (onPart: (part: HeatPart) => void, onLink: (state: LinkState) => void) => () => void;
  row: number;
  minutes: number;
  /** Price rows shown at first. */
  startRows: number;
  look: HeatLook;
  priceText: (ticks: number) => string;
}

/** A live heatmap on a canvas: it holds the columns, follows the newest second, and zooms and moves. Used by the gold and the Indian heatmap. */
export function useHeatChart({ open, row, minutes, startRows, look, priceText }: Setup) {
  const [link, setLink] = useState<LinkState>(NOTHING);
  const [shown, setShown] = useState<HeatShown | null>(null);
  const [reading, setReading] = useState<CellReading | null>(null);
  const [live, setLive] = useState(true);

  const store = useRef(new HeatStore(row, minutes));
  const view = useRef<HeatView>({ right: 0, span: START_SECONDS, mid: 0, height: startRows * row });
  /** What still moves by itself: the newest second, the middle price, the time shown. */
  const keep = useRef({ time: true, price: true, span: true });
  const best = useRef<[number, number] | null>(null);
  const scale = useRef<Scale>({ kind: look.scale, low: 0, high: 1 });
  const looks = useRef(look);
  const colours = useRef<Colours | null>(null);
  const tables = useRef<{ all: Uint32Array; asks?: Uint32Array } | null>(null);
  const painter = useRef<HeatPainter | null>(null);

  const { box, canvas, redraw, handlers } = useChartCanvas<HeatView>(AXIS, {
    paint: (ctx, width, height, pointer) => {
      const { stops, asks, least, marks, overlay } = looks.current;
      const c = (colours.current ??= readColours());
      tables.current ??= { all: colourTable(scale.current, stops(c), least), asks: asks && colourTable(scale.current, asks(c), least) };
      painter.current ??= new HeatPainter();
      painter.current.draw(ctx, { store: store.current, view: view.current, width, height, colours: c, table: tables.current.all, asks: tables.current.asks, marks, pointer, best: best.current, priceText, overlay });
      if (pointer !== null && store.current.last !== null) setReading(readCell(store.current, view.current, pointer.x, pointer.y, width - AXIS.right, height - AXIS.bottom));
    },
    restyle: () => { colours.current = null; tables.current = null; },
    view: () => view.current,
    pan: (start, dx, dy, w, h, time, price) => {
      view.current = { ...start, right: start.right - (dx / w) * start.span * 1000, mid: start.mid + (dy / h) * start.height };
      if (time) keep.current.time = false;
      if (price) keep.current.price = false;
      setLive(keep.current.time && keep.current.price);
      redraw();
    },
    zoomBy,
    goLive,
    left: () => setReading(null),
  });

  const measure = useCallback(() => {
    const s = store.current;
    scale.current = scaleOf(s, looks.current.scale);
    tables.current = null;
    const last = s.last;
    setShown(last === null ? null : { scale: scale.current, rows: largestRows(last, s.row, 10), seconds: s.columns.length, at: last.t });
  }, []);

  useEffect(() => {
    store.current = new HeatStore(row, minutes);
    const limits = limitsFor(row, minutes);
    view.current = { ...view.current, height: startRows * row, span: Math.min(view.current.span, limits.maxSpan) };
    keep.current = { ...keep.current, time: true, price: true };
    setLive(true);
    setReading(null);
    let centred = false;
    let measured = 0;
    return open((part) => {
      if (part.first) { store.current.clear(); centred = false; }
      store.current.add(part.columns, part.trades);
      best.current = part.best;
      const last = store.current.last;
      if (last !== null && !centred) {
        centred = true;
        if (keep.current.price) view.current = { ...view.current, mid: (last.bid + last.ask) / 2 };
      }
      if (keep.current.span && keep.current.time) view.current = { ...view.current, span: openingSpan(store.current) };
      view.current = follow(view.current, store.current, keep.current.time, keep.current.price);
      if (part.last && (last?.t ?? 0) !== measured) { measured = last?.t ?? 0; measure(); }
      redraw();
    }, setLink);
  }, [open, row, minutes, startRows, measure, redraw]);

  useEffect(() => {
    looks.current = look;
    measure();
    redraw();
  }, [look, measure, redraw]);

  function zoomBy(time: number, price: number, ax = 1, ay = 0.5) {
    if (time !== 1) keep.current.span = false;
    // While live, the newest second stays at the right edge.
    const next = zoom(view.current, time, price, keep.current.time ? 1 : ax, keep.current.price ? 0.5 : ay, limitsFor(row, minutes));
    view.current = follow(next, store.current, keep.current.time, keep.current.price);
    redraw();
  }

  function goLive() {
    keep.current = { ...keep.current, time: true, price: true };
    const last = store.current.last;
    if (last !== null) view.current = follow({ ...view.current, mid: (last.bid + last.ask) / 2 }, store.current, true, true);
    setLive(true);
    redraw();
  }

  function pause() {
    keep.current = { time: false, price: false, span: false };
    setLive(false);
  }

  /** Downloads the picture. Both texts get the time of the newest second. */
  function save(title: (stamp: string) => string, name: string) {
    if (canvas.current === null || shown === null) return;
    const stamp = new Date(shown.at).toISOString();
    savePicture(canvas.current, title(stamp), `${name}-${stamp.slice(0, 19).replace(/:/g, "")}Z.png`, colours.current ?? readColours());
  }

  return { box, canvas, handlers, link, shown, reading, live, zoomBy, goLive, pause, save };
}
