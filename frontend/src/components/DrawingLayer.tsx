import { useEffect, useRef, useState } from "react";
import type { IChartApi, ISeriesApi, Logical } from "lightweight-charts";
import type { Bar } from "../lib/candles";
import {
  HIT_TOLERANCE, barStepSeconds, clampPoint, distance, logicalToTime, pickShape, priceString, timeToLogical, toPrimitive, translateShape,
  type Bounds, type Pt, type Shape,
} from "../lib/drawingGeometry";
import { newDrawingId, type Drawing, type DrawingTool } from "../lib/drawingsStore";

interface Props {
  host: HTMLElement | null;
  chart: IChartApi | null;
  series: ISeriesApi<"Candlestick"> | null;
  bars: Bar[];
  drawings: Drawing[];
  tool: DrawingTool;
  selectedId: string | null;
  /** While replaying, nothing is painted to the right of the newest bar. */
  replay: boolean;
  onChange: (next: Drawing[]) => void;
  onSelect: (id: string | null) => void;
  onToolChange: (tool: DrawingTool) => void;
}

interface Item {
  id: string;
  shape: Shape;
  label?: string;
}

interface Frame {
  bounds: Bounds;
  maxX: number | undefined;
  items: Item[];
}

const MIN_DRAG = 4;

/** Paints the drawings over the chart and handles drawing, selecting and moving them. */
export function DrawingLayer(props: Props) {
  const { host, tool, selectedId } = props;
  const [frame, setFrame] = useState<Frame | null>(null);
  const live = useRef(props);
  live.current = props;
  const frameRef = useRef<Frame | null>(null);
  const draftRef = useRef<Drawing | null>(null);
  const signature = useRef("");

  const helpers = () => {
    const { chart: c, series: s, bars: b, host: h } = live.current;
    if (!c || !s || !h) return null;
    try {
      return buildHelpers(c, s, b, h);
    } catch {
      // The chart was removed since the last render; the next render hands over the new one.
      return null;
    }
  };

  const buildHelpers = (c: IChartApi, s: ISeriesApi<"Candlestick">, b: Bar[], h: HTMLElement) => {
    const times = b.map((bar) => bar.time as number);
    const step = barStepSeconds(times);
    const ts = c.timeScale();
    const bounds: Bounds = { width: Math.max(0, ts.width()), height: Math.max(0, h.clientHeight - ts.height()) };
    const xOf = (time: number) => ts.logicalToCoordinate(timeToLogical(times, time, step) as Logical);
    const yOf = (price: string) => s.priceToCoordinate(Number(price));
    const timeAt = (x: number) => {
      const logical = ts.coordinateToLogical(x);
      return logical === null ? null : logicalToTime(times, logical, step);
    };
    const priceAt = (y: number) => {
      const price = s.coordinateToPrice(y);
      return price === null ? null : priceString(price as number);
    };
    return { times, bounds, xOf, yOf, timeAt, priceAt };
  };

  const shapeOf = (d: Drawing, h: NonNullable<ReturnType<typeof helpers>>): Shape | null => {
    if (d.kind === "hline") {
      const y = h.yOf(d.price);
      return y === null ? null : { kind: "hline", y };
    }
    if (d.kind === "vline") {
      const x = h.xOf(d.time);
      return x === null ? null : { kind: "vline", x };
    }
    const ax = h.xOf(d.a.time);
    const bx = h.xOf(d.b.time);
    const ay = h.yOf(d.a.price);
    const by = h.yOf(d.b.price);
    if (ax === null || bx === null || ay === null || by === null) return null;
    return { kind: d.kind, a: { x: ax, y: ay }, b: { x: bx, y: by } };
  };

  /** Turns a moved or drawn pixel shape back into stored values read off the chart's scales. */
  const drawingFrom = (id: string, shape: Shape, h: NonNullable<ReturnType<typeof helpers>>): Drawing | null => {
    if (shape.kind === "hline") {
      const price = h.priceAt(shape.y);
      return price === null ? null : { id, kind: "hline", price };
    }
    if (shape.kind === "vline") {
      const time = h.timeAt(shape.x);
      return time === null ? null : { id, kind: "vline", time };
    }
    const at = h.timeAt(shape.a.x);
    const bt = h.timeAt(shape.b.x);
    const ap = h.priceAt(shape.a.y);
    const bp = h.priceAt(shape.b.y);
    if (at === null || bt === null || ap === null || bp === null) return null;
    return { id, kind: shape.kind, a: { time: at, price: ap }, b: { time: bt, price: bp } };
  };

  // Recomputed every frame while there is something to show: the price scale can change without an event.
  useEffect(() => {
    let raf = 0;
    const tick = () => {
      raf = window.requestAnimationFrame(tick);
      const h = helpers();
      const { drawings: list } = live.current;
      const d = draftRef.current;
      if (!h || (list.length === 0 && !d)) {
        if (frameRef.current !== null) {
          frameRef.current = null;
          signature.current = "";
          setFrame(null);
        }
        return;
      }
      const lastBar = h.times[h.times.length - 1];
      const lastX = live.current.replay && lastBar !== undefined ? h.xOf(lastBar) : null;
      const items: Item[] = [];
      for (const item of d ? [...list.filter((x) => x.id !== d.id), d] : list) {
        const shape = shapeOf(item, h);
        if (shape) items.push({ id: item.id, shape, label: item.kind === "hline" ? item.price : undefined });
      }
      const next: Frame = { bounds: h.bounds, maxX: lastX ?? undefined, items };
      const sig = JSON.stringify([next.bounds, next.maxX, next.items]);
      if (sig !== signature.current) {
        signature.current = sig;
        frameRef.current = next;
        setFrame(next);
      }
    };
    raf = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(raf);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Pointer handling on the chart host, in the capture phase so a hit never starts a chart pan.
  useEffect(() => {
    if (!host) return;
    let gesture:
      | { mode: "draw"; start: Pt; id: string; tool: DrawingTool }
      | { mode: "move"; start: Pt; id: string; original: Shape }
      | null = null;

    const point = (event: PointerEvent): Pt => {
      const rect = host.getBoundingClientRect();
      return { x: event.clientX - rect.left, y: event.clientY - rect.top };
    };
    const lock = (locked: boolean) => live.current.chart?.applyOptions({ handleScroll: !locked, handleScale: !locked });

    const onDown = (event: PointerEvent) => {
      if (event.button !== 0) return;
      const h = helpers();
      const f = frameRef.current;
      if (!h) return;
      const p = point(event);
      if (p.x < 0 || p.y < 0 || p.x > h.bounds.width || p.y > h.bounds.height) return;
      const { tool: t } = live.current;
      if (t === "select") {
        const hit = f ? pickShape(f.items, p, HIT_TOLERANCE) : null;
        live.current.onSelect(hit ? hit.id : null);
        if (!hit) return;
        event.preventDefault();
        event.stopPropagation();
        lock(true);
        gesture = { mode: "move", start: p, id: hit.id, original: hit.shape };
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      lock(true);
      const start = clampPoint(p, h.bounds);
      const id = newDrawingId();
      gesture = { mode: "draw", start, id, tool: t };
      const shape: Shape = t === "hline" ? { kind: "hline", y: start.y } : t === "vline" ? { kind: "vline", x: start.x } : { kind: t === "rect" ? "rect" : "trend", a: start, b: start };
      const d = drawingFrom(id, shape, h);
      draftRef.current = d;
    };

    const onMove = (event: PointerEvent) => {
      if (!gesture) return;
      const h = helpers();
      if (!h) return;
      const p = clampPoint(point(event), h.bounds);
      let shape: Shape;
      if (gesture.mode === "move") {
        shape = translateShape(gesture.original, p.x - gesture.start.x, p.y - gesture.start.y, h.bounds);
      } else if (gesture.tool === "hline") {
        shape = { kind: "hline", y: p.y };
      } else if (gesture.tool === "vline") {
        shape = { kind: "vline", x: p.x };
      } else {
        shape = { kind: gesture.tool === "rect" ? "rect" : "trend", a: gesture.start, b: p };
      }
      const d = drawingFrom(gesture.id, shape, h);
      if (d) draftRef.current = d;
    };

    const onUp = (event: PointerEvent) => {
      if (!gesture) return;
      const g = gesture;
      gesture = null;
      lock(false);
      const d = draftRef.current;
      draftRef.current = null;
      if (!d) return;
      const { drawings: list, onChange, onSelect, onToolChange } = live.current;
      if (g.mode === "move") {
        if (distance(g.start, point(event)) >= 1) onChange(list.map((x) => (x.id === d.id ? d : x)));
        return;
      }
      const long = g.tool === "hline" || g.tool === "vline" || distance(g.start, point(event)) >= MIN_DRAG;
      if (!long) return;
      onChange([...list, d]);
      onSelect(d.id);
      onToolChange("select");
    };

    host.addEventListener("pointerdown", onDown, true);
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
    return () => {
      host.removeEventListener("pointerdown", onDown, true);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
      // The parent removes the chart before this cleanup runs on unmount; a removed chart throws "Object is disposed".
      try {
        live.current.chart?.applyOptions({ handleScroll: true, handleScale: true });
      } catch {
        // Nothing left to unlock.
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [host]);

  useEffect(() => {
    if (host) host.style.cursor = tool === "select" ? "" : "crosshair";
  }, [host, tool]);

  if (!frame) return null;
  const { bounds, maxX, items } = frame;
  return (
    <svg className="drawing-layer" width={bounds.width} height={bounds.height} role="img" aria-label="Chart drawings" data-count={items.length}>
      {items.map((item) => {
        const primitive = toPrimitive(item.shape, bounds, maxX);
        if (!primitive) return null;
        const selected = item.id === selectedId;
        const cls = `drawing drawing-${item.shape.kind}${selected ? " drawing-selected" : ""}`;
        return (
          <g key={item.id} className={cls} data-drawing-id={item.id} data-kind={item.shape.kind}>
            {primitive.type === "line"
              ? <line x1={primitive.x1} y1={primitive.y1} x2={primitive.x2} y2={primitive.y2} />
              : <rect x={primitive.x} y={primitive.y} width={primitive.width} height={primitive.height} />}
            {item.label !== undefined && primitive.type === "line" && (
              <text x={Math.max(4, primitive.x2 - 4)} y={primitive.y1 - 4} textAnchor="end">{item.label}</text>
            )}
          </g>
        );
      })}
    </svg>
  );
}
