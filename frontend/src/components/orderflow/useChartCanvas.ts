import { useCallback, useEffect, useLayoutEffect, useRef, type KeyboardEvent, type PointerEvent } from "react";

export interface Point { x: number; y: number }

/** What a chart does with the moves of the pointer, the wheel and the keys. `V` is its view. Sizes are those of the plot, without the axes. */
export interface ChartMoves<V> {
  paint: (ctx: CanvasRenderingContext2D, width: number, height: number, pointer: Point | null) => void;
  /** The theme changed: read the colours again. */
  restyle: () => void;
  view: () => V;
  /** Show `start` moved by this many pixels; only the directions that are true were meant. */
  pan: (start: V, dx: number, dy: number, w: number, h: number, time: boolean, price: boolean) => void;
  /** Factors for the time and the prices shown, around a point given as shares of the plot. */
  zoomBy: (time: number, price: number, ax?: number, ay?: number) => void;
  goLive: () => void;
  /** The pointer left the plot. */
  left: () => void;
  /** Pressed and released without moving. */
  pick?: (at: Point, w: number, h: number) => void;
}

const MOVED = 3;

/** The canvas of a live chart: drawn once for each screen refresh at most, moved by mouse, touch and keys. */
export function useChartCanvas<V>(axis: { right: number; bottom: number }, moves: ChartMoves<V>) {
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const frame = useRef(0);
  const pointer = useRef<Point | null>(null);
  const drag = useRef<{ x: number; y: number; view: V; moved: boolean } | null>(null);
  const latest = useRef(moves);
  useLayoutEffect(() => { latest.current = moves; });

  const plot = useCallback(() => ({ w: Math.max(1, (box.current?.clientWidth ?? 0) - axis.right), h: Math.max(1, (box.current?.clientHeight ?? 0) - axis.bottom) }), [axis]);

  const paint = useCallback(() => {
    frame.current = 0;
    const target = canvas.current;
    const ctx = target?.getContext("2d");
    if (!target || !ctx || box.current === null) return;
    const width = box.current.clientWidth;
    const height = box.current.clientHeight;
    const dpr = window.devicePixelRatio || 1;
    if (target.width !== Math.round(width * dpr) || target.height !== Math.round(height * dpr)) {
      target.width = Math.round(width * dpr);
      target.height = Math.round(height * dpr);
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    latest.current.paint(ctx, width, height, pointer.current);
  }, []);

  /** None while nothing changes. */
  const redraw = useCallback(() => { if (frame.current === 0) frame.current = window.requestAnimationFrame(paint); }, [paint]);

  useEffect(() => {
    const theme = new MutationObserver(() => { latest.current.restyle(); redraw(); });
    theme.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    const size = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(redraw);
    if (box.current !== null) size?.observe(box.current);
    return () => { theme.disconnect(); size?.disconnect(); window.cancelAnimationFrame(frame.current); frame.current = 0; };
  }, [redraw]);

  useEffect(() => {
    const target = canvas.current;
    if (target === null) return;
    // Added by hand: React's own wheel handler cannot stop the page from scrolling.
    const wheel = (event: WheelEvent) => {
      event.preventDefault();
      const area = target.getBoundingClientRect();
      const w = area.width - axis.right;
      const h = area.height - axis.bottom;
      const x = event.clientX - area.left;
      const factor = Math.exp(Math.max(-100, Math.min(100, event.deltaY || event.deltaX)) * 0.002);
      const price = event.shiftKey || x > w;
      latest.current.zoomBy(price ? 1 : factor, price ? factor : 1, Math.min(1, x / w), Math.min(1, (event.clientY - area.top) / h));
    };
    target.addEventListener("wheel", wheel, { passive: false });
    return () => target.removeEventListener("wheel", wheel);
  }, [axis]);

  const at = (event: PointerEvent<HTMLCanvasElement>): Point => {
    const area = event.currentTarget.getBoundingClientRect();
    return { x: event.clientX - area.left, y: event.clientY - area.top };
  };

  function leave() {
    pointer.current = null;
    latest.current.left();
    redraw();
  }

  function move(event: PointerEvent<HTMLCanvasElement>) {
    const { w, h } = plot();
    const { x, y } = at(event);
    pointer.current = x <= w && y <= h ? { x, y } : null;
    if (pointer.current === null) latest.current.left();
    const from = drag.current;
    if (from !== null) {
      const dx = x - from.x;
      const dy = y - from.y;
      from.moved = from.moved || Math.abs(dx) + Math.abs(dy) > MOVED;
      if (from.moved) latest.current.pan(from.view, dx, dy, w, h, Math.abs(dx) > MOVED, Math.abs(dy) > MOVED);
    }
    redraw();
  }

  function press(event: PointerEvent<HTMLCanvasElement>) {
    drag.current = { ...at(event), view: latest.current.view(), moved: false };
    event.currentTarget.setPointerCapture?.(event.pointerId);
  }

  function release(event: PointerEvent<HTMLCanvasElement>) {
    const { w, h } = plot();
    const point = at(event);
    if (drag.current !== null && !drag.current.moved && point.x <= w) latest.current.pick?.(point, w, h);
    drag.current = null;
  }

  function key(event: KeyboardEvent<HTMLCanvasElement>) {
    const { w, h } = plot();
    const { view, pan, zoomBy, goLive } = latest.current;
    const actions: Record<string, () => void> = {
      ArrowLeft: () => pan(view(), w / 10, 0, w, h, true, false),
      ArrowRight: () => pan(view(), -w / 10, 0, w, h, true, false),
      ArrowUp: () => pan(view(), 0, h / 10, w, h, false, true),
      ArrowDown: () => pan(view(), 0, -h / 10, w, h, false, true),
      "+": () => zoomBy(0.8, 1),
      "=": () => zoomBy(0.8, 1),
      "-": () => zoomBy(1.25, 1),
      Home: goLive,
    };
    if (actions[event.key] === undefined) return;
    event.preventDefault();
    actions[event.key]();
  }

  return {
    box, canvas, redraw, plot,
    handlers: { onPointerMove: move, onPointerDown: press, onPointerUp: release, onPointerCancel: () => { drag.current = null; leave(); }, onPointerLeave: leave, onKeyDown: key },
  };
}
