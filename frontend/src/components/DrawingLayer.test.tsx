// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import type { IChartApi, ISeriesApi } from "lightweight-charts";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Bar } from "../lib/candles";
import type { Drawing, DrawingTool } from "../lib/drawingsStore";
import { DrawingLayer } from "./DrawingLayer";

afterEach(() => {
  cleanup();
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

/* A stand-in chart: one bar every 10 px and 60 s, and the price is 1000 minus the y coordinate. */
const range = vi.fn();
const chart = {
  timeScale: () => ({
    width: () => 800, height: () => 20,
    logicalToCoordinate: (logical: number) => logical * 10,
    coordinateToLogical: (x: number) => x / 10,
    setVisibleLogicalRange: range,
    getVisibleLogicalRange: () => ({ from: 0, to: 80 }),
    subscribeVisibleLogicalRangeChange: () => undefined,
    unsubscribeVisibleLogicalRangeChange: () => undefined,
  }),
  applyOptions: () => undefined,
} as unknown as IChartApi;
const series = { priceToCoordinate: (price: number) => 1000 - price, coordinateToPrice: (y: number) => 1000 - y } as unknown as ISeriesApi<"Candlestick">;
const bars = Array.from({ length: 40 }, (_, i) => ({ time: i * 60, open: 700, high: 705, low: 695, close: 700 })) as unknown as Bar[];

function setup(start: DrawingTool, saved: Drawing[] = [], options: { magnet?: boolean; locked?: boolean; replay?: boolean } = {}) {
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
  const host = document.createElement("div");
  Object.defineProperty(host, "clientHeight", { value: 420 });
  host.getBoundingClientRect = () => ({ left: 0, top: 0 }) as DOMRect;
  document.body.appendChild(host);
  const changes: Drawing[][] = [];
  function Harness() {
    const [drawings, setDrawings] = useState(saved);
    const [tool, setTool] = useState<DrawingTool>(start);
    const [selected, setSelected] = useState<string | null>(null);
    return (
      <DrawingLayer host={host} chart={chart} series={series} bars={bars} drawings={drawings} tool={tool} selectedId={selected} stamp="🚀" replay={false} {...options}
        onChange={(next) => { changes.push(next); setDrawings(next); }} onSelect={setSelected} onToolChange={setTool} />
    );
  }
  render(<Harness />);
  const down = (x: number, y: number) => fireEvent.pointerDown(host, { button: 0, clientX: x, clientY: y });
  const move = (x: number, y: number) => fireEvent.pointerMove(window, { clientX: x, clientY: y, buttons: 1 });
  const up = (x: number, y: number) => fireEvent.pointerUp(window, { clientX: x, clientY: y });
  const click = (x: number, y: number) => { down(x, y); up(x, y); };
  return { changes, down, move, up, click };
}

// jsdom has no PointerEvent; a MouseEvent of the same type carries the fields the layer reads.
if (typeof window.PointerEvent === "undefined") vi.stubGlobal("PointerEvent", class extends MouseEvent {});

const last = (changes: Drawing[][]) => changes[changes.length - 1];

describe("DrawingLayer", () => {
  it("places a Long position with one click, target above at twice the stop's distance", async () => {
    const { changes, click } = setup("long");
    click(100, 200);
    const [d] = last(changes);
    expect(d).toMatchObject({ kind: "long", points: [{ time: 600, price: "800.00" }, { time: 1560, price: "880.00" }, { time: 1560, price: "760.00" }] });
    await waitFor(() => expect(screen.getByRole("img", { name: "Chart drawings" }).textContent).toContain("R:R 2.00"));
  });

  it("scrolls the chart along when a position would run off the right edge", () => {
    range.mockClear();
    const inside = setup("long");
    inside.click(100, 200);
    expect(range).not.toHaveBeenCalled();
    cleanup();
    const edge = setup("long");
    edge.click(700, 200); // the box ends at x 860 on an 800 wide chart, plus room for its labels
    expect(range).toHaveBeenCalledWith({ from: 15, to: 95 });
  });

  it("places a Short position with the target below", () => {
    const { changes, click } = setup("short");
    click(100, 200);
    expect(last(changes)[0]).toMatchObject({ kind: "short", points: [{ price: "800.00" }, { price: "720.00" }, { price: "840.00" }] });
  });

  it("takes one click for each point of a pattern", () => {
    const { changes, click } = setup("abcd");
    click(50, 300);
    click(100, 200);
    click(150, 260);
    expect(changes).toHaveLength(0);
    click(200, 150);
    const [d] = last(changes);
    expect(d.kind).toBe("abcd");
    expect("points" in d && d.points.map((p) => p.price)).toEqual(["700.00", "800.00", "740.00", "850.00"]);
  });

  it("keeps a brush stroke's path and drops a drag that went nowhere", () => {
    const brush = setup("brush");
    brush.down(10, 10);
    brush.move(30, 30);
    brush.move(60, 20);
    brush.up(60, 20);
    const [d] = last(brush.changes);
    expect("points" in d && d.points).toHaveLength(3);
    cleanup();
    const ray = setup("ray");
    ray.click(10, 10);
    expect(ray.changes).toHaveLength(0);
  });

  it("draws a two-point tool by dragging and a one-point tool by clicking", async () => {
    const circle = setup("circle");
    circle.down(100, 100);
    circle.move(140, 130);
    circle.up(140, 130);
    expect(last(circle.changes)[0]).toMatchObject({ kind: "circle", points: [{ time: 600, price: "900.00" }, { time: 840, price: "870.00" }] });
    cleanup();
    const cross = setup("cross");
    cross.click(200, 300);
    expect(last(cross.changes)[0]).toMatchObject({ kind: "cross", points: [{ time: 1200, price: "700.00" }] });
    await waitFor(() => expect(document.querySelector("g.drawing-cross text")?.textContent).toBe("700.00"));
    cleanup();
    const range = setup("pricerange");
    range.down(100, 300);
    range.move(150, 200);
    range.up(150, 200);
    await waitFor(() => expect(document.querySelector("g.drawing-pricerange text")?.textContent).toBe("+100.00 (+14.29%)"));
  });

  it("takes a path corner by corner and ends it on a double-click", () => {
    const path = setup("polyline");
    path.click(100, 100);
    path.click(150, 60);
    path.click(200, 120);
    expect(path.changes).toHaveLength(0); // still being drawn
    fireEvent.pointerDown(document.body.firstElementChild as HTMLElement, { button: 0, clientX: 200, clientY: 120, detail: 2 });
    const [d] = last(path.changes);
    expect(d).toMatchObject({ kind: "polyline" });
    expect("points" in d && d.points).toHaveLength(3);
  });

  it("types the words of a callout after its pointer is dragged out", () => {
    const callout = setup("callout");
    callout.down(100, 200);
    callout.move(180, 120);
    callout.up(180, 120);
    expect(callout.changes).toHaveLength(0);
    const box = screen.getByLabelText("Note text");
    fireEvent.change(box, { target: { value: "resistance" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(last(callout.changes)[0]).toMatchObject({ kind: "callout", text: "resistance", points: [{ time: 600, price: "800.00" }, { time: 1080, price: "880.00" }] });
  });

  it("restyles, copies and deletes the selected drawing from its bar, and a move keeps the look", async () => {
    const line: Drawing = { id: "t", kind: "trend", a: { time: 600, price: "800.00" }, b: { time: 1800, price: "800.00" } };
    const s = setup("select", [line]);
    await waitFor(() => expect(document.querySelector("g.drawing-trend")).toBeTruthy());
    expect(screen.queryByRole("toolbar", { name: "Trend line style" })).toBeNull();
    s.click(120, 200); // on the line: selects it
    fireEvent.click(await screen.findByRole("button", { name: "Green colour" }));
    fireEvent.click(screen.getByRole("button", { name: "Line width 2, change" }));
    fireEvent.click(screen.getByRole("button", { name: "Line style Solid, change" }));
    expect(last(s.changes)[0]).toMatchObject({ id: "t", style: { color: "up", width: 3, dash: "dashed" } });
    await waitFor(() => expect(document.querySelector("g.drawing-trend")?.getAttribute("class")).toContain("drawing-c-up drawing-w-3 drawing-d-dashed"));
    s.down(120, 200);
    s.move(120, 260);
    s.up(120, 260);
    expect(last(s.changes)[0]).toMatchObject({ id: "t", a: { price: "740.00" }, style: { color: "up", width: 3, dash: "dashed" } });
    fireEvent.click(screen.getByRole("button", { name: "Duplicate drawing" }));
    expect(last(s.changes)).toHaveLength(2);
    expect(last(s.changes)[1]).toMatchObject({ kind: "trend", style: { color: "up" } });
    fireEvent.click(await screen.findByRole("button", { name: "Delete drawing" })); // the copy is the selected one now
    expect(last(s.changes).map((d) => d.id)).toEqual(["t"]);
    await waitFor(() => expect(screen.queryByRole("toolbar", { name: "Trend line style" })).toBeNull());
  });

  it("types a text note and places a symbol", () => {
    const note = setup("text");
    note.click(100, 100);
    const box = screen.getByLabelText("Note text");
    fireEvent.change(box, { target: { value: " breakout " } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(last(note.changes)[0]).toMatchObject({ kind: "text", text: "breakout" });
    cleanup();
    const stamp = setup("stamp");
    stamp.click(100, 100);
    expect(last(stamp.changes)[0]).toMatchObject({ kind: "stamp", text: "🚀" });
  });

  it("measures without saving, and zooms to the bars dragged across", async () => {
    const measure = setup("measure");
    measure.down(100, 300);
    measure.move(200, 200);
    measure.up(200, 200);
    expect(measure.changes).toHaveLength(0);
    await waitFor(() => expect(screen.getByRole("img", { name: "Chart drawings" }).textContent).toContain("+100.00"));
    cleanup();
    const zoom = setup("zoom");
    zoom.down(100, 100);
    zoom.move(300, 200);
    zoom.up(300, 200);
    expect(zoom.changes).toHaveLength(0);
    expect(range).toHaveBeenCalledWith({ from: 10, to: 30 });
  });

  it("sticks a new point to the nearest candle price with the magnet, and not without it", () => {
    // Bars sit every 10 px; a high of 705 is at y 295, a low of 695 at y 305.
    const on = setup("hline", [], { magnet: true });
    on.click(103, 280);
    expect(last(on.changes)[0]).toMatchObject({ kind: "hline", price: "705.00" });
    cleanup();
    const off = setup("hline");
    off.click(103, 280);
    expect(last(off.changes)[0]).toMatchObject({ price: "720.00" });
    cleanup();
    const far = setup("hline", [], { magnet: true });
    far.click(103, 100);
    expect(last(far.changes)[0]).toMatchObject({ price: "900.00" });
  });

  it("keeps a position whole at the replay cursor, and cuts other drawings there", async () => {
    // The newest bar is at x 390.
    const { changes, click } = setup("long", [], { replay: true });
    click(600, 200);
    expect(last(changes)[0]).toMatchObject({ points: [{ time: 39 * 60 }, { time: 55 * 60 }, { time: 55 * 60 }] });
    await waitFor(() => expect(document.querySelector('[data-kind="long"] .drawing-marks')).toBeTruthy());
    expect(document.querySelector('[data-kind="long"] .drawing-marks')!.hasAttribute("clip-path")).toBe(false);
    cleanup();
    const saved: Drawing[] = [{ id: "r", kind: "ray", points: [{ time: 60, price: "800.00" }, { time: 120, price: "810.00" }] }];
    setup("select", saved, { replay: true });
    await waitFor(() => expect(document.querySelector('[data-kind="ray"] .drawing-marks')).toBeTruthy());
    expect(document.querySelector('[data-kind="ray"] .drawing-marks')!.getAttribute("clip-path")).toContain("drawing-clip");
  });

  it("leaves a locked drawing alone", async () => {
    const saved: Drawing[] = [{ id: "h", kind: "hline", price: "800.00" }];
    const { changes, down, move, up } = setup("select", saved, { locked: true });
    await waitFor(() => expect(screen.getByRole("img", { name: "Chart drawings" })).toBeTruthy());
    down(100, 200);
    move(100, 100);
    up(100, 100);
    expect(changes).toHaveLength(0);
    expect(document.querySelector(".drawing-selected")).toBeNull();
  });

  it("drags the target of a selected position by its dot", async () => {
    const saved: Drawing[] = [{ id: "p", kind: "long", points: [{ time: 600, price: "800.00" }, { time: 1560, price: "880.00" }, { time: 1560, price: "760.00" }] }];
    const { changes, down, move, up, click } = setup("select", saved);
    await waitFor(() => expect(screen.getByRole("img", { name: "Chart drawings" })).toBeTruthy());
    click(150, 150); // inside the box: selects it
    await waitFor(() => expect(document.querySelectorAll(".drawing-handle")).toHaveLength(4));
    down(100, 120); // the target's dot
    move(100, 70);
    up(100, 70);
    expect(last(changes)[0]).toMatchObject({ points: [{ price: "800.00" }, { price: "930.00" }, { price: "760.00" }] });
  });
});
