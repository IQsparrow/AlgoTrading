import type { IChartApi } from "lightweight-charts";

const removed = new WeakSet<IChartApi>();

/**
 * Removes a chart and remembers it. lightweight-charts does not throw when a removed chart is used later: the call
 * schedules a draw that throws "Object is disposed" in the next animation frame. React runs a parent's cleanup before
 * its children's, so a child must ask `isChartAlive` before it touches the chart in its own cleanup.
 */
export function removeChart(chart: IChartApi): void {
  removed.add(chart);
  chart.remove();
}

export function isChartAlive(chart: IChartApi | null | undefined): chart is IChartApi {
  return chart != null && !removed.has(chart);
}