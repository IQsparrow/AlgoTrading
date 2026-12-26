import { useEffect, useId, useRef, useState } from "react";
import type { IChartApi, ISeriesApi, Logical } from "lightweight-charts";
import type { Bar } from "../lib/candles";
import {
  HIT_TOLERANCE, barStepSeconds, clampPoint, distance, handlesOf, isPointShape, logicalToTime, marksOf, pickShape, priceString, reshape,
  snapPoint, timeToLogical, toPrimitive, translateShape,
  type Bounds, type Mark, type PointShape, type Pt, type Shape,
} from "../lib/drawingGeometry";
import { isChartAlive } from "../lib/chartLifecycle";
import {
  MAX_TEXT, duplicateDrawing, isOpenKind, maxPoints, newDrawingId,
  type AnchorPoint, type Drawing, type DrawingStyle, type DrawingTool, type PointKind,
} from "../lib/drawingsStore";
import { PATTERN_LETTERS, TOOL_INFO, dateRangeLabel, fibLevels, legRatios, measureLabel, positionLabels, priceRangeLabel, shownPrice } from "../lib/drawingTools";
import { DrawingStyleBar } from "./DrawingStyleBar";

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
  /** The symbol the Symbols tool places. */
  stamp?: string;
  /** New points and dragged dots stick to the candle prices. */
  magnet?: boolean;
  /** Drawings cannot be selected, moved or reshaped. */
  locked?: boolean;
  onChange: (next: Drawing[]) => void;
  onSelect: (id: string | null) => void;
  onToolChange: (tool: DrawingTool) => void;
}

interface Item {
  id: string;
  shape: Shape;
  label?: string;
  style?: DrawingStyle;
}

/** Where words are being typed: a note at `at`, or a callout whose pointer starts at `from`. */
interface Typing {
  at: Pt;
  from?: Pt;
}

const styleClass = (style: DrawingStyle | undefined): string =>
  `${style?.color ? ` drawing-c-${style.color}` : ""}${style?.width ? ` drawing-w-${style.width}` : ""}${style?.dash ? ` drawing-d-${style.dash}` : ""}`;

/** A measurement is shown like a drawing and never saved. */
type Shown = Drawing | { id: string; kind: "measure"; points: AnchorPoint[] };

interface Frame {
  bounds: Bounds;
  maxX: number | undefined;
  items: Item[];
}

const MIN_DRAG = 4;
const HANDLE_REACH = 8;
const BRUSH_STEP = 3;
const POSITION_WIDTH = 160;
const ROOM_MARGIN = 90; // for the labels past the box

/** True when two frames paint the same thing, so the layer need not render again. */
function sameFrame(a: Frame | null, b: Frame | null): boolean {
  if (a === b) return true;
  if (!a || !b) return false;
  if (a.bounds.width !== b.bounds.width || a.bounds.height !== b.bounds.height || a.maxX !== b.maxX || a.items.length !== b.items.length) return false;
  return JSON.stringify(a.items) === JSON.stringify(b.items);
}

/** The shape a tool starts with when the pointer goes down at `p`. */
function startShape(tool: DrawingTool, p: Pt, bounds: Bounds, stamp: string): Shape | null {
  switch (tool) {
    case "select":
    case "text": return null;
    case "zoom": return { kind: "rect", a: p, b: p };
    case "hline": return { kind: "hline", y: p.y };
    case "vline": return { kind: "vline", x: p.x };
    case "trend":
    case "rect": return { kind: tool, a: p, b: p };
    case "stamp": return { kind: tool, pts: [p], text: stamp };
    case "long":
    case "short": {
      const size = Math.min(80, Math.max(20, bounds.height * 0.1));
      const up = tool === "long" ? -1 : 1;
      const x = p.x + POSITION_WIDTH;
      return { kind: tool, pts: [p, { x, y: p.y + up * 2 * size }, { x, y: p.y - up * size }] };
    }
    default: {
      const gesture = TOOL_INFO[tool].gesture;
      if (gesture === "drag") return { kind: tool, pts: [p, p] };
      if (gesture === "click" || gesture === "free") return { kind: tool, pts: [p] };
      return null; // placed point by point
    }
  }
}

function paintMark(mark: Mark, key: number) {
  const tone = "tone" in mark && mark.tone && mark.tone !== "plain" ? ` drawing-${mark.tone}` : "";
  switch (mark.type) {
    case "line": return <line key={key} className={`${mark.dashed ? "drawing-dashed" : ""}${tone}`} x1={mark.x1} y1={mark.y1} x2={mark.x2} y2={mark.y2} />;
    case "rect": return <rect key={key} className={`${mark.box ? "drawing-box" : ""}${tone}`} x={mark.x} y={mark.y} width={mark.width} height={mark.height} />;
    case "ellipse": return <ellipse key={key} cx={mark.cx} cy={mark.cy} rx={mark.rx} ry={mark.ry} />;
    case "path": {
      const d = mark.points.map((p, i) => `${i === 0 ? "M" : "L"}${p.x} ${p.y}`).join(" ") + (mark.closed ? " Z" : "");
      return <path key={key} className={`${mark.solid ? "drawing-solid" : mark.closed ? "drawing-filled" : ""}${mark.dashed ? " drawing-dashed" : ""}`} d={d} />;
    }
    case "text": return <text key={key} className={`${mark.big ? "drawing-big" : ""}${tone}`} x={mark.x} y={mark.y} textAnchor={mark.anchor ?? "start"}>{mark.text}</text>;
  }
}

/** Paints the drawings over the chart and handles drawing, selecting and moving them. */
export function DrawingLayer(props: Props) {
  const { host, tool, selectedId } = props;
  const [frame, setFrame] = useState<Frame | null>(null);
  /** Where words are being typed, or null. */
  const [typing, setTyping] = useState<Typing | null>(null);
  const clipId = `drawing-clip-${useId().replace(/:/g, "")}`;
  const live = useRef(props);
  live.current = props;
  const frameRef = useRef<Frame | null>(null);
  const draftRef = useRef<Shown | null>(null);
  const measureRef = useRef<Shown | null>(null);
  /** Points already placed by a tool that takes one click per point. */
  const placedRef = useRef<{ id: string; pts: Pt[] } | null>(null);

  const helpers = () => {
    const { chart: c, series: s, bars: b, host: h } = live.current;
    // A removed chart is replaced on the next render; every other fault is real and is not caught.
    if (!isChartAlive(c) || !s || !h) return null;
    return buildHelpers(c, s, b, h);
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

  const shapeOf = (d: Shown, h: NonNullable<ReturnType<typeof helpers>>): Shape | null => {
    if (d.kind === "hline") {
      const y = h.yOf(d.price);
      return y === null ? null : { kind: "hline", y };
    }
    if (d.kind === "vline") {
      const x = h.xOf(d.time);
      return x === null ? null : { kind: "vline", x };
    }
    const at = (p: AnchorPoint): Pt | null => {
      const x = h.xOf(p.time);
      const y = h.yOf(p.price);
      return x === null || y === null ? null : { x, y };
    };
    if (d.kind === "trend" || d.kind === "rect") {
      const a = at(d.a);
      const b = at(d.b);
      return a && b ? { kind: d.kind, a, b } : null;
    }
    const pts = d.points.map(at);
    if (pts.some((p) => p === null)) return null;
    const shape: PointShape = { kind: d.kind, pts: pts as Pt[] };
    if (d.kind === "measure") return { ...shape, labels: [measureLabel(d.points[0], d.points[1] ?? d.points[0], live.current.bars)] };
    if (d.kind === "fib" || d.kind === "fibext") {
      shape.rows = fibLevels(d).flatMap((level) => {
        const y = h.yOf(level.price);
        return y === null ? [] : [{ y, label: level.label }];
      });
    } else if (d.kind === "long" || d.kind === "short") {
      shape.labels = positionLabels(d, live.current.bars);
    } else if (d.kind === "hray" || d.kind === "cross" || d.kind === "pricelabel") {
      shape.labels = [shownPrice(Number(d.points[0].price))];
    } else if (d.kind === "info" || d.kind === "range") {
      shape.labels = [measureLabel(d.points[0], d.points[1] ?? d.points[0], live.current.bars)];
    } else if (d.kind === "pricerange") {
      shape.labels = [priceRangeLabel(d.points[0], d.points[1] ?? d.points[0])];
    } else if (d.kind === "daterange") {
      shape.labels = [dateRangeLabel(d.points[0], d.points[1] ?? d.points[0], live.current.bars)];
    } else if (d.kind === "text" || d.kind === "stamp" || d.kind === "callout") {
      shape.text = d.text;
    } else {
      const letters = PATTERN_LETTERS[d.kind];
      const ratios = d.kind === "xabcd" || d.kind === "abcd" ? legRatios(d.points) : [];
      if (letters) shape.labels = letters.map((letter, i) => (i >= 2 && ratios[i - 2] ? `${letter} ${ratios[i - 2]}` : letter));
    }
    return shape;
  };

  /** Turns a moved or drawn pixel shape back into stored values read off the chart's scales. */
  const drawingFrom = (id: string, shape: Shape, h: NonNullable<ReturnType<typeof helpers>>): Shown | null => {
    if (shape.kind === "hline") {
      const price = h.priceAt(shape.y);
      return price === null ? null : { id, kind: "hline", price };
    }
    if (shape.kind === "vline") {
      const time = h.timeAt(shape.x);
      return time === null ? null : { id, kind: "vline", time };
    }
    const anchor = (p: Pt): AnchorPoint | null => {
      const time = h.timeAt(p.x);
      const price = h.priceAt(p.y);
      return time === null || price === null ? null : { time, price };
    };
    if (!isPointShape(shape)) {
      if (!("a" in shape)) return null;
      const a = anchor(shape.a);
      const b = anchor(shape.b);
      return a && b ? { id, kind: shape.kind, a, b } : null;
    }
    const points = shape.pts.map(anchor);
    if (points.some((p) => p === null)) return null;
    if (shape.kind === "measure") return { id, kind: "measure", points: points as AnchorPoint[] };
    return { id, kind: shape.kind, points: points as AnchorPoint[], ...(shape.text === undefined ? {} : { text: shape.text }) };
  };

  /**
   * The frame is worked out again only when something that moves a drawing changes: the visible range, the
   * size, the bars, the drawings, a gesture, or a pointer or wheel action that can rescale the price axis.
   * Several triggers in one frame are drawn once; nothing runs while the chart is idle.
   */
  const pending = useRef(0);
  const recompute = () => {
    const h = helpers();
    const { drawings: list } = live.current;
    const d = draftRef.current;
    const measure = measureRef.current;
    if (!h || (list.length === 0 && !d && !measure)) {
      if (frameRef.current !== null) {
        frameRef.current = null;
        setFrame(null);
      }
      return;
    }
    const lastBar = h.times[h.times.length - 1];
    const lastX = live.current.replay && lastBar !== undefined ? h.xOf(lastBar) : null;
    const items: Item[] = [];
    const shown: Shown[] = d ? [...list.filter((x) => x.id !== d.id), d] : [...list];
    if (measure && measure.id !== d?.id) shown.push(measure);
    // A drawing being moved is rebuilt from its pixels, so its look is read from the saved one.
    const styles = new Map(list.map((x) => [x.id, x.style]));
    for (const item of shown) {
      const shape = shapeOf(item, h);
      if (shape) items.push({ id: item.id, shape, label: item.kind === "hline" ? item.price : undefined, style: styles.get(item.id) });
    }
    const next: Frame = { bounds: h.bounds, maxX: lastX ?? undefined, items };
    if (!sameFrame(frameRef.current, next)) {
      frameRef.current = next;
      setFrame(next);
    }
  };
  const schedule = useRef(() => undefined as void);
  schedule.current = () => {
    if (pending.current !== 0) return;
    pending.current = window.requestAnimationFrame(() => {
      pending.current = 0;
      recompute();
    });
  };
  useEffect(() => () => {
    if (pending.current !== 0) window.cancelAnimationFrame(pending.current);
    pending.current = 0;
  }, []);

  // A new list (another chart's save, another instrument) ends a measurement.
  useEffect(() => {
    measureRef.current = null;
  }, [props.drawings]);

  // Another tool, or Escape: whatever was half placed is dropped.
  useEffect(() => {
    placedRef.current = null;
    draftRef.current = null;
    if (tool !== "select") measureRef.current = null;
    setTyping(null);
    schedule.current();
  }, [tool]);

  // Drawings, bars, replay or the chart itself changed.
  useEffect(() => {
    schedule.current();
  }, [props.drawings, props.bars, props.replay, props.chart, props.series, host]);

  // The view moved or the chart changed size.
  useEffect(() => {
    const chart = props.chart;
    if (!isChartAlive(chart) || !host) return;
    const onChange = () => schedule.current();
    const scale = chart.timeScale();
    scale.subscribeVisibleLogicalRangeChange(onChange);
    const observer = new ResizeObserver(onChange);
    observer.observe(host);
    // The price axis can be dragged or wheeled without a range event.
    const onPointer = (event: PointerEvent) => {
      if (event.buttons !== 0) onChange();
    };
    host.addEventListener("wheel", onChange, { passive: true });
    host.addEventListener("pointermove", onPointer);
    host.addEventListener("pointerup", onChange);
    host.addEventListener("dblclick", onChange);
    return () => {
      observer.disconnect();
      host.removeEventListener("wheel", onChange);
      host.removeEventListener("pointermove", onPointer);
      host.removeEventListener("pointerup", onChange);
      host.removeEventListener("dblclick", onChange);
      if (isChartAlive(chart)) scale.unsubscribeVisibleLogicalRangeChange(onChange);
    };
  }, [props.chart, host]);

  /** Keeps a finished drawing, selects it and returns to the pointer. */
  const commit = (d: Shown | null) => {
    if (!d || d.kind === "measure") return;
    const { drawings: list, onChange, onSelect, onToolChange } = live.current;
    onChange([...list, d]);
    onSelect(d.id);
    onToolChange("select");
  };

  /** A position placed near the right edge scrolls the chart along, so its box can be read. */
  const makeRoom = (rightEdge: number, width: number) => {
    const scale = live.current.chart?.timeScale();
    const range = scale?.getVisibleLogicalRange();
    const over = rightEdge + ROOM_MARGIN - width;
    if (!scale || !range || over <= 0 || width <= 0) return;
    const bars = (over * (range.to - range.from)) / width;
    scale.setVisibleLogicalRange({ from: range.from + bars, to: range.to + bars });
  };

  // Pointer handling on the chart host, in the capture phase so a hit never starts a chart pan.
  useEffect(() => {
    if (!host) return;
    let gesture:
      | { mode: "draw"; start: Pt; id: string; tool: DrawingTool; shape: Shape }
      | { mode: "move"; start: Pt; id: string; original: Shape; text?: string }
      | { mode: "handle"; start: Pt; id: string; original: Shape; index: number }
      | { mode: "text"; start: Pt }
      | null = null;

    const point = (event: PointerEvent): Pt => {
      const rect = host.getBoundingClientRect();
      return { x: event.clientX - rect.left, y: event.clientY - rect.top };
    };
    const lock = (locked: boolean) => live.current.chart?.applyOptions({ handleScroll: !locked, handleScale: !locked });
    const snap = (p: Pt, h: NonNullable<ReturnType<typeof helpers>>): Pt => {
      const { magnet, chart: c, series: s, bars: b } = live.current;
      const logical = magnet ? c?.timeScale().coordinateToLogical(p.x) : null;
      const bar = logical == null ? undefined : b[Math.round(logical)];
      if (!bar || !s) return p;
      const x = h.xOf(bar.time as number);
      const ys = [bar.open, bar.high, bar.low, bar.close].flatMap((price) => s.priceToCoordinate(price) ?? []);
      return x === null ? p : snapPoint(p, x, ys);
    };
    /** In replay a position starts at or before the newest bar: its box may run on into the empty space. */
    const beforeCursor = (p: Pt, h: NonNullable<ReturnType<typeof helpers>>): Pt => {
      const last = h.times[h.times.length - 1];
      const x = live.current.replay && last !== undefined ? h.xOf(last) : null;
      return x === null || p.x <= x ? p : { x, y: p.y };
    };
    const isPosition = (kind: string) => kind === "long" || kind === "short";
    const draft = (id: string, shape: Shape) => {
      const h = helpers();
      const d = h ? drawingFrom(id, shape, h) : null;
      if (d) draftRef.current = d;
      schedule.current();
    };
    /** The shape of a point-by-point tool: the placed points, with the pointer standing for the rest. */
    const placedShape = (kind: PointKind, pts: Pt[], p: Pt): PointShape => {
      if (kind === "polyline") return { kind, pts: [...pts, p] };
      const all = [...pts, ...Array.from({ length: maxPoints(kind) - pts.length }, () => p)];
      const twoFirst = kind === "channel" || kind === "pitchfork" || kind === "triangle";
      return { kind, pts: twoFirst && pts.length < 2 ? all.slice(0, 2) : all };
    };
    const freehand = (t: DrawingTool) => t === "brush" || t === "highlighter";

    const onDown = (event: PointerEvent) => {
      if (event.button !== 0) return;
      const h = helpers();
      const f = frameRef.current;
      if (!h) return;
      const p = point(event);
      if (p.x < 0 || p.y < 0 || p.x > h.bounds.width || p.y > h.bounds.height) return;
      const { tool: t, selectedId: current, stamp = "★" } = live.current;
      const take = () => {
        event.preventDefault();
        event.stopPropagation();
        lock(true);
      };
      if (t === "select") {
        if (measureRef.current) {
          measureRef.current = null;
          schedule.current();
        }
        if (live.current.locked) return;
        const selected = f?.items.find((item) => item.id === current);
        const index = selected ? handlesOf(selected.shape).findIndex((handle) => distance(handle, p) <= HANDLE_REACH) : -1;
        if (selected && index >= 0) {
          take();
          gesture = { mode: "handle", start: p, id: selected.id, original: selected.shape, index };
          return;
        }
        const hit = f ? pickShape(f.items, p, HIT_TOLERANCE, h.bounds) : null;
        live.current.onSelect(hit ? hit.id : null);
        if (!hit) return;
        take();
        gesture = { mode: "move", start: p, id: hit.id, original: hit.shape };
        return;
      }
      take();
      const free = clampPoint(p, h.bounds);
      const start = freehand(t) || t === "zoom" || t === "text" || t === "stamp" ? free : snap(free, h);
      if (t === "text") {
        gesture = { mode: "text", start };
        return;
      }
      if (TOOL_INFO[t].gesture === "points") {
        const kind = t as PointKind;
        const placed = placedRef.current ?? { id: newDrawingId(), pts: [] };
        // A path has no fixed number of corners: a double-click, or a click on its last corner, ends it.
        const last = placed.pts[placed.pts.length - 1];
        const closing = kind === "polyline" && last !== undefined && (event.detail >= 2 || distance(last, start) <= HANDLE_REACH);
        if (!closing) placed.pts.push(start);
        lock(false);
        if (closing && placed.pts.length < 2) return;
        if (closing || placed.pts.length >= maxPoints(kind)) {
          placedRef.current = null;
          draftRef.current = null;
          commit(drawingFrom(placed.id, { kind, pts: placed.pts }, h));
          schedule.current();
          return;
        }
        placedRef.current = placed;
        draft(placed.id, placedShape(kind, placed.pts, start));
        return;
      }
      const shape = startShape(t, isPosition(t) ? beforeCursor(start, h) : start, h.bounds, stamp);
      if (!shape) return;
      const id = newDrawingId();
      measureRef.current = null;
      gesture = { mode: "draw", start, id, tool: t, shape };
      draft(id, shape);
    };

    const onMove = (event: PointerEvent) => {
      const h = helpers();
      if (!h) return;
      const free = clampPoint(point(event), h.bounds);
      const { tool: t } = live.current;
      // Moving a whole drawing, the brush and the zoom box follow the pointer exactly.
      const exact = gesture?.mode === "move" || (gesture?.mode === "draw" && (freehand(gesture.tool) || gesture.tool === "zoom"));
      const p = exact ? free : snap(free, h);
      if (!gesture) {
        const placed = placedRef.current;
        if (placed) draft(placed.id, placedShape(t as PointKind, placed.pts, p));
        return;
      }
      if (gesture.mode === "text") return;
      if (gesture.mode === "move") {
        const { original, start } = gesture;
        let dx = p.x - start.x;
        if (isPointShape(original) && isPosition(original.kind)) dx = beforeCursor({ x: original.pts[0].x + dx, y: 0 }, h).x - original.pts[0].x;
        draft(gesture.id, translateShape(original, dx, p.y - start.y, h.bounds));
        return;
      }
      if (gesture.mode === "handle") {
        const entryDot = gesture.index === 0 && isPosition(gesture.original.kind);
        draft(gesture.id, reshape(gesture.original, gesture.index, entryDot ? beforeCursor(p, h) : p));
        return;
      }
      const g = gesture;
      let shape = g.shape;
      if (shape.kind === "hline") shape = { kind: "hline", y: p.y };
      else if (shape.kind === "vline") shape = { kind: "vline", x: p.x };
      else if ("a" in shape) shape = { ...shape, b: p };
      else if (shape.kind === "brush" || shape.kind === "highlighter") {
        const last = shape.pts[shape.pts.length - 1];
        if (distance(last, p) < BRUSH_STEP || shape.pts.length >= maxPoints(shape.kind)) return;
        shape = { ...shape, pts: [...shape.pts, p] };
      } else if (TOOL_INFO[g.tool].gesture === "drag" && shape.pts.length === 2) {
        shape = { ...shape, pts: [g.start, p] };
      } else return; // placed where it was clicked
      g.shape = shape;
      draft(g.id, shape);
    };

    const onUp = (event: PointerEvent) => {
      if (!gesture) return;
      const g = gesture;
      gesture = null;
      lock(false);
      if (g.mode === "text") {
        setTyping({ at: g.start });
        return;
      }
      if (g.mode === "draw" && g.tool === "callout" && isPointShape(g.shape)) {
        // The pointer line stays on the chart while the words are typed at its far end.
        if (distance(g.start, point(event)) < MIN_DRAG) {
          draftRef.current = null;
          schedule.current();
          return;
        }
        setTyping({ at: g.shape.pts[1], from: g.shape.pts[0] });
        return;
      }
      const d = draftRef.current;
      draftRef.current = null;
      schedule.current();
      const { drawings: list, onChange, onToolChange, chart } = live.current;
      const moved = distance(g.start, point(event));
      if (g.mode === "move" || g.mode === "handle") {
        // The look is not part of the pixels, so it is carried over from the saved drawing.
        if (d && d.kind !== "measure" && moved >= 1) onChange(list.map((x) => (x.id === d.id ? ({ ...d, ...(x.style ? { style: x.style } : {}) } as Drawing) : x)));
        return;
      }
      const needsDrag = TOOL_INFO[g.tool].gesture === "drag";
      if (needsDrag && moved < MIN_DRAG) return;
      if (g.tool === "zoom") {
        const scale = chart?.timeScale();
        const h = helpers();
        const end = h ? clampPoint(point(event), h.bounds).x : g.start.x;
        const from = scale?.coordinateToLogical(Math.min(g.start.x, end));
        const to = scale?.coordinateToLogical(Math.max(g.start.x, end));
        if (scale && from != null && to != null && to - from >= 2) scale.setVisibleLogicalRange({ from, to });
        onToolChange("select");
        return;
      }
      if (g.tool === "measure") {
        measureRef.current = d;
        onToolChange("select");
        schedule.current();
        return;
      }
      if (freehand(g.tool) && (!d || !("points" in d) || !isOpenKind(d.kind) || d.points.length < 2)) return;
      commit(d);
      const bounds = helpers()?.bounds;
      if (bounds && isPointShape(g.shape) && isPosition(g.shape.kind)) makeRoom(g.shape.pts[1].x, bounds.width);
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
      // On unmount the parent has already removed the chart (parents clean up first).
      const chart = live.current.chart;
      if (isChartAlive(chart)) chart.applyOptions({ handleScroll: true, handleScale: true });
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [host]);

  useEffect(() => {
    if (host) host.style.cursor = tool === "select" ? "" : "crosshair";
  }, [host, tool]);

  const finishText = (words: string) => {
    const typed = typing;
    setTyping(null);
    draftRef.current = null;
    schedule.current();
    const h = helpers();
    const note = words.trim().slice(0, MAX_TEXT);
    if (!typed || !h || !note) {
      props.onToolChange("select");
      return;
    }
    const shape: PointShape = typed.from ? { kind: "callout", pts: [typed.from, typed.at], text: note } : { kind: "text", pts: [typed.at], text: note };
    commit(drawingFrom(newDrawingId(), shape, h));
  };

  const input = typing && <TextNote at={typing.at} onDone={finishText} />;
  const chosen = tool === "select" && !props.locked && !typing ? props.drawings.find((d) => d.id === selectedId) : undefined;
  const restyle = (style: DrawingStyle) => props.onChange(props.drawings.map((d) => (d.id === chosen?.id ? { ...d, style } : d)));
  const copy = () => {
    if (!chosen) return;
    const twin = duplicateDrawing(chosen, barStepSeconds(props.bars.map((bar) => bar.time as number)));
    props.onChange([...props.drawings, twin]);
    props.onSelect(twin.id);
  };
  const remove = () => {
    props.onChange(props.drawings.filter((d) => d.id !== chosen?.id));
    props.onSelect(null);
  };
  const bar = chosen && <DrawingStyleBar name={TOOL_INFO[chosen.kind].label} style={chosen.style} onStyle={restyle} onDuplicate={copy} onDelete={remove} />;
  if (!frame) return input || null;
  const { bounds, maxX, items } = frame;
  const limit = maxX === undefined ? bounds.width : Math.max(0, Math.min(bounds.width, maxX));
  return (
    <>
      <svg className="drawing-layer" width={bounds.width} height={bounds.height} role="img" aria-label="Chart drawings" data-count={items.length}>
        <clipPath id={clipId}>
          <rect x={0} y={0} width={limit} height={bounds.height} />
        </clipPath>
        {items.map((item) => {
          const selected = item.id === selectedId;
          const cls = `drawing drawing-${item.shape.kind}${styleClass(item.style)}${selected ? " drawing-selected" : ""}`;
          // A position entered before the replay cursor is shown whole: its right side holds no bars, only the plan.
          const whole = isPointShape(item.shape) && (item.shape.kind === "long" || item.shape.kind === "short") && item.shape.pts[0].x <= limit + 0.5;
          const handles = selected ? handlesOf(item.shape).filter((p) => whole || p.x <= limit) : [];
          let body;
          if (isPointShape(item.shape)) {
            body = <g className="drawing-marks" clipPath={whole ? undefined : `url(#${clipId})`}>{marksOf(item.shape, bounds).map(paintMark)}</g>;
          } else {
            const primitive = toPrimitive(item.shape, bounds, maxX);
            if (!primitive) return null;
            body = (
              <>
                {primitive.type === "line"
                  ? <line x1={primitive.x1} y1={primitive.y1} x2={primitive.x2} y2={primitive.y2} />
                  : <rect x={primitive.x} y={primitive.y} width={primitive.width} height={primitive.height} />}
                {item.label !== undefined && primitive.type === "line" && (
                  <text x={Math.max(4, primitive.x2 - 4)} y={primitive.y1 - 4} textAnchor="end">{item.label}</text>
                )}
              </>
            );
          }
          return (
            <g key={item.id} className={cls} data-drawing-id={item.id} data-kind={item.shape.kind}>
              {body}
              {handles.map((p, i) => <circle key={i} className="drawing-handle" cx={p.x} cy={p.y} r={4} />)}
            </g>
          );
        })}
      </svg>
      {bar}
      {input}
    </>
  );
}

/** The box a text note is typed into. Enter or leaving it keeps the words; Escape drops them. */
function TextNote({ at, onDone }: { at: Pt; onDone: (words: string) => void }) {
  const [words, setWords] = useState("");
  const done = useRef(false);
  const box = useRef<HTMLInputElement>(null);
  const finish = (value: string) => {
    if (done.current) return;
    done.current = true;
    onDone(value);
  };
  useEffect(() => box.current?.focus(), []);
  return (
    <input ref={box} className="drawing-text-input" aria-label="Note text" maxLength={MAX_TEXT} value={words} style={{ left: at.x, top: Math.max(0, at.y - 16) }}
      onChange={(e) => setWords(e.target.value)} onBlur={() => finish(words)}
      onKeyDown={(e) => {
        if (e.key === "Enter") finish(words);
        else if (e.key === "Escape") finish("");
        else return;
        e.preventDefault();
        e.stopPropagation();
      }} />
  );
}
