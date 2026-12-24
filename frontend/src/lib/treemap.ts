/** Squarified treemap (Bruls, Huizing, van Wijk): rectangles with areas in proportion to weights, kept close to square. */
export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface Placed<T> extends Rect {
  item: T;
}

function worst(row: number[], side: number): number {
  const sum = row.reduce((a, b) => a + b, 0);
  const max = Math.max(...row);
  const min = Math.min(...row);
  return Math.max((side * side * max) / (sum * sum), (sum * sum) / (side * side * min));
}

/**
 * Lays `items` out inside `width` x `height`, largest weight first. Items with no positive weight are left out.
 * Every weight is raised to at least `minShare` of the total so a tiny item still gets a tile you can click.
 */
export function treemap<T>(items: readonly T[], weight: (item: T) => number, width: number, height: number, minShare = 0): Placed<T>[] {
  const raw = items.map((item) => ({ item, value: weight(item) })).filter((e) => Number.isFinite(e.value) && e.value > 0);
  if (raw.length === 0 || width <= 0 || height <= 0) return [];
  const rawTotal = raw.reduce((a, e) => a + e.value, 0);
  const entries = raw.map((e) => ({ item: e.item, value: Math.max(e.value, rawTotal * minShare) })).sort((a, b) => b.value - a.value);
  const total = entries.reduce((a, e) => a + e.value, 0);
  const scale = (width * height) / total;
  const areas = entries.map((e) => e.value * scale);

  const out: Placed<T>[] = [];
  let free: Rect = { x: 0, y: 0, w: width, h: height };
  let row: number[] = [];
  let rowStart = 0;

  const flush = () => {
    const sum = row.reduce((a, b) => a + b, 0);
    const horizontal = free.w >= free.h; // the row is a column along the short side
    const side = horizontal ? free.h : free.w;
    const thick = side > 0 ? sum / side : 0;
    let offset = 0;
    row.forEach((area, i) => {
      const length = thick > 0 ? area / thick : 0;
      out.push(horizontal
        ? { item: entries[rowStart + i].item, x: free.x, y: free.y + offset, w: thick, h: length }
        : { item: entries[rowStart + i].item, x: free.x + offset, y: free.y, w: length, h: thick });
      offset += length;
    });
    free = horizontal ? { x: free.x + thick, y: free.y, w: free.w - thick, h: free.h } : { x: free.x, y: free.y + thick, w: free.w, h: free.h - thick };
    rowStart += row.length;
    row = [];
  };

  areas.forEach((area) => {
    const side = Math.min(free.w, free.h);
    if (row.length > 0 && worst([...row, area], side) > worst(row, side)) flush();
    row.push(area);
  });
  if (row.length > 0) flush();
  return out;
}
