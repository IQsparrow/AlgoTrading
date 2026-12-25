import { expect, it, vi } from "vitest";
import type { IChartApi } from "lightweight-charts";
import { firstView, keepView, type FlowBar } from "./flowChart";

const bars = (count: number) => Array.from({ length: count }, (_, i) => ({ time: new Date(i * 60_000).toISOString() }) as FlowBar);

it("shows more bars as they come, until the chart is moved", () => {
  const setVisibleLogicalRange = vi.fn();
  const chart = { timeScale: () => ({ setVisibleLogicalRange }) } as unknown as IChartApi;
  const drawn = (count: number, stepMs = 60_000) => ({ bars: bars(count), stepMs });
  const shown = (view: { from: number; to: number } | null, before: number, now: number, step = 60_000) => {
    keepView(chart, view, drawn(before), drawn(now, step));
    return setVisibleLogicalRange.mock.lastCall?.[0] as unknown;
  };
  expect(shown(firstView(10), 10, 60)).toEqual({ from: -2, to: 73 });
  expect(shown(firstView(300), 300, 301)).toEqual({ from: 181, to: 314 });
  expect(shown({ from: 5, to: 40 }, 300, 301)).toEqual({ from: 5, to: 40 }); // looking back
  expect(shown({ from: 280, to: 305 }, 300, 301)).toEqual({ from: 281, to: 306 }); // zoomed in at the newest bar
  expect(shown({ from: 5, to: 40 }, 300, 100, 180_000)).toEqual(firstView(100)); // another bar length
});
