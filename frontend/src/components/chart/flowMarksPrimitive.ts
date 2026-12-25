import type {
  AutoscaleInfo, IChartApi, ISeriesApi, ISeriesPrimitive, ISeriesPrimitivePaneRenderer, ISeriesPrimitivePaneView, Logical, SeriesAttachedParameter,
  SeriesPrimitivePaneViewZOrder, SeriesType, Time,
} from "lightweight-charts";
import type { FlowMarks } from "../../lib/flowMarks";

export interface MarkColours { up: string; down: string; muted: string; text: string; amber: string }

const NONE: FlowMarks = { walls: [], gaps: [], breaks: [], swings: [], pairs: [], absorbed: [] };
const LABEL_SPACE = 14;

/** Walls, price gaps, swings, breaks and candidates over the candles (OF-903). All bars have the same length and none is left out. */
export class FlowMarksPrimitive implements ISeriesPrimitive<Time> {
  private chart: IChartApi | null = null;
  private series: ISeriesApi<SeriesType> | null = null;
  private requestUpdate: (() => void) | null = null;
  private marks = NONE;
  private firstMs = 0;
  private stepMs = 60_000;
  private count = 0;
  private colours: MarkColours;
  private readonly views: ISeriesPrimitivePaneView[];

  constructor(colours: MarkColours) {
    this.colours = colours;
    const view = (zOrder: SeriesPrimitivePaneViewZOrder, draw: (c: CanvasRenderingContext2D, width: number) => void): ISeriesPrimitivePaneView => {
      const renderer: ISeriesPrimitivePaneRenderer = {
        draw: (target) => target.useMediaCoordinateSpace(({ context, mediaSize }) => {
          if (this.count === 0) return;
          context.save();
          draw(context, mediaSize.width);
          context.restore();
        }),
      };
      return { renderer: () => renderer, zOrder: () => zOrder };
    };
    this.views = [view("bottom", (c, width) => this.drawGaps(c, width)), view("top", (c, width) => this.drawLines(c, width))];
  }

  attached({ chart, series, requestUpdate }: SeriesAttachedParameter<Time>): void {
    this.chart = chart;
    this.series = series;
    this.requestUpdate = requestUpdate;
  }

  detached(): void {
    this.chart = null;
    this.series = null;
    this.requestUpdate = null;
  }

  paneViews(): readonly ISeriesPrimitivePaneView[] {
    return this.views;
  }

  /** The price scale also shows the nearest wall on each side. All of them would press the candles flat. */
  autoscaleInfo(): AutoscaleInfo | null {
    const standing = this.marks.walls.filter((w) => w.to === null);
    const [bids, asks] = (["BID", "ASK"] as const).map((side) => standing.filter((w) => w.side === side).map((w) => w.price));
    const prices = [...(bids.length > 0 ? [Math.max(...bids)] : []), ...(asks.length > 0 ? [Math.min(...asks)] : [])];
    return prices.length === 0 ? null : { priceRange: { minValue: Math.min(...prices), maxValue: Math.max(...prices) } };
  }

  setMarks(marks: FlowMarks, firstMs: number, stepMs: number, count: number): void {
    Object.assign(this, { marks, firstMs, stepMs, count });
    this.requestUpdate?.();
  }

  setColours(colours: MarkColours): void {
    this.colours = colours;
    this.requestUpdate?.();
  }

  /** The place of a moment; a bar's middle is half a bar after its start. */
  private x(at: number): number | null {
    const scale = this.chart?.timeScale();
    const zero = scale?.logicalToCoordinate(0 as Logical) ?? null;
    const far = scale?.logicalToCoordinate(100 as Logical) ?? null;
    return zero === null || far === null ? null : zero + ((at - this.firstMs) / this.stepMs - 0.5) * ((far - zero) / 100);
  }

  private y(price: number): number | null {
    return this.series?.priceToCoordinate(price) ?? null;
  }

  private end(to: number | null): number | null {
    return this.x(to ?? this.firstMs + this.count * this.stepMs);
  }

  private drawGaps(c: CanvasRenderingContext2D, width: number) {
    for (const gap of this.marks.gaps) {
      const [from, to, top, bottom] = [this.x(gap.from), this.end(gap.to), this.y(gap.high), this.y(gap.low)];
      if (from === null || to === null || top === null || bottom === null || to < 0 || from > width) continue;
      c.fillStyle = gap.way === "UP" ? this.colours.up : this.colours.down;
      c.globalAlpha = gap.to === null ? 0.18 : 0.07;
      c.fillRect(from, top, Math.max(2, to - from), Math.max(1, bottom - top));
      if (gap.to !== null) continue;
      c.globalAlpha = 0.6;
      c.strokeStyle = this.colours.muted;
      c.strokeRect(from + 0.5, top + 0.5, Math.max(2, to - from), Math.max(1, bottom - top));
    }
  }

  private drawLines(c: CanvasRenderingContext2D, width: number) {
    c.font = "11px 'JetBrains Mono', monospace";
    c.textBaseline = "middle";
    this.drawWalls(c, width);
    const half = this.stepMs / 2;
    c.globalAlpha = 1;
    c.strokeStyle = c.fillStyle = this.colours.amber;
    for (const b of this.marks.breaks) {
      const [from, to, y] = [this.x(b.from + half), this.x(b.to + half), this.y(b.price)];
      if (from === null || to === null || y === null) continue;
      this.line(c, from, y, to, y);
      c.textAlign = "center";
      c.fillText(b.label, (from + to) / 2, y - 8);
    }
    c.setLineDash([5, 4]);
    c.strokeStyle = this.colours.text;
    for (const p of this.marks.pairs) {
      const [from, to, first, second] = [this.x(p.from + half), this.x(p.to + half), this.y(p.first), this.y(p.second)];
      if (from !== null && to !== null && first !== null && second !== null) this.line(c, from, first, to, second);
    }
    c.setLineDash([]);
    c.fillStyle = this.colours.muted;
    for (const s of this.marks.swings) {
      const [x, y] = [this.x(s.at + half), this.y(s.price)];
      if (x === null || y === null) continue;
      const up = s.high ? -1 : 1; // the tip points at the bar
      c.beginPath();
      c.moveTo(x, y + 3 * up);
      c.lineTo(x - 4, y + 10 * up);
      c.lineTo(x + 4, y + 10 * up);
      c.fill();
    }
    for (const a of this.marks.absorbed) {
      const [x, y] = [this.x(a.at + half), this.y(a.price)];
      if (x === null || y === null) continue;
      c.strokeStyle = this.colours.text;
      c.fillStyle = a.bought ? this.colours.up : this.colours.down;
      c.beginPath();
      c.arc(x, y, 5, 0, 2 * Math.PI);
      c.fill();
      c.stroke();
    }
  }

  private drawWalls(c: CanvasRenderingContext2D, width: number) {
    const labels: { y: number; x: number; text: string; colour: string }[] = [];
    for (const wall of this.marks.walls) {
      const [from, to, y] = [this.x(wall.from), this.end(wall.to), this.y(wall.price)];
      if (from === null || to === null || y === null || to < 0 || from > width) continue;
      const colour = wall.side === "BID" ? this.colours.up : this.colours.down;
      const height = 2 + 6 * wall.weight;
      c.fillStyle = colour;
      c.globalAlpha = wall.to === null ? 0.85 : 0.3;
      c.fillRect(from, y - height / 2, Math.max(3, to - from), height);
      if (wall.to === null) labels.unshift({ y, x: to + 6, text: wall.label, colour });
    }
    c.globalAlpha = 1;
    c.textAlign = "left";
    const used: number[] = []; // the walls that stand out most come first; a label that would cover one of theirs is left out
    for (const label of labels) {
      if (used.some((y) => Math.abs(y - label.y) < LABEL_SPACE)) continue;
      used.push(label.y);
      c.fillStyle = label.colour;
      c.fillText(label.text, Math.min(label.x, width - c.measureText(label.text).width - 4), label.y);
    }
  }

  private line(c: CanvasRenderingContext2D, x1: number, y1: number, x2: number, y2: number) {
    c.beginPath();
    c.moveTo(x1, y1);
    c.lineTo(x2, y2);
    c.stroke();
  }
}
