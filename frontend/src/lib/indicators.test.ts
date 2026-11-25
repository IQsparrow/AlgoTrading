import type { UTCTimestamp } from "lightweight-charts";
import { describe, expect, it } from "vitest";
import type { IndicatorResponse, IndicatorRow } from "../api/types";
import type { Bar } from "./candles";
import { alignHigherSeries, alignHistogram, alignSeries, buildOverlays, buildPane, type LinePoint } from "./indicators";

const DAY = 86400;
const T0 = Date.UTC(2024, 0, 1) / 1000;
const UP = "#26a69a";
const DOWN = "#ef5350";

function bar(i: number): Bar {
  return {
    time: (T0 + i * DAY) as UTCTimestamp,
    open: 1,
    high: 1,
    low: 1,
    close: 1,
    volume: 0,
  };
}

function iso(i: number): string {
  return new Date((T0 + i * DAY) * 1000).toISOString();
}

const BARS = [0, 1, 2, 3].map(bar);

function response(name: string, series: Record<string, IndicatorRow[]>): IndicatorResponse {
  return { name, timeframe: "1d", params: {}, series };
}

describe("alignSeries", () => {
  it("maps values onto bar times and leaves warm-up bars as whitespace", () => {
    const rows: IndicatorRow[] = [
      [iso(0), null],
      [iso(1), "10.5"],
      [iso(2), "11"],
    ];
    expect(alignSeries(rows, BARS)).toEqual([
      { time: BARS[0].time },
      { time: BARS[1].time, value: 10.5 },
      { time: BARS[2].time, value: 11 },
      { time: BARS[3].time },
    ]);
  });

  it("ignores rows that fall outside the loaded bars", () => {
    const rows: IndicatorRow[] = [[iso(9), "99"]];
    const out = alignSeries(rows, BARS);
    expect(out).toHaveLength(BARS.length);
    expect(out.every((p) => !("value" in p))).toBe(true);
  });
});

describe("alignHistogram", () => {
  it("colors positive and zero bars green, negative bars red, and keeps whitespace", () => {
    const rows: IndicatorRow[] = [
      [iso(0), "2"],
      [iso(1), "-1"],
      [iso(2), "0"],
    ];
    expect(alignHistogram(rows, BARS)).toEqual([
      { time: BARS[0].time, value: 2, color: UP },
      { time: BARS[1].time, value: -1, color: DOWN },
      { time: BARS[2].time, value: 0, color: UP },
      { time: BARS[3].time },
    ]);
  });
});

describe("buildOverlays", () => {
  const ema = response("EMA", { value: [[iso(0), "1"], [iso(1), "2"]] });

  it("returns nothing when no overlay is enabled", () => {
    expect(buildOverlays([], { EMA20: ema }, BARS)).toEqual([]);
  });

  it("draws an enabled overlay that has a response", () => {
    const lines = buildOverlays(["EMA20"], { EMA20: ema }, BARS);
    expect(lines).toHaveLength(1);
    expect(lines[0]).toMatchObject({ key: "EMA20", title: "EMA 20", color: "#e3b341" });
    expect(lines[0].data).toHaveLength(BARS.length);
  });

  it("skips an enabled overlay whose response has not arrived yet", () => {
    expect(buildOverlays(["SMA50"], { EMA20: ema }, BARS)).toEqual([]);
  });
});

describe("alignHigherSeries", () => {
  const HTF = 2 * DAY;
  const htfRow = (k: number, v: string | null): IndicatorRow => [
    new Date((T0 + k * HTF) * 1000).toISOString(),
    v,
  ];
  const values = (pts: LinePoint[]) => pts.map((p) => ("value" in p ? p.value : null));
  const six = [0, 1, 2, 3, 4, 5].map(bar);

  it("shows a higher-timeframe value only after its bar has closed", () => {
    const out = alignHigherSeries([htfRow(0, "10"), htfRow(1, "20")], six, HTF);
    expect(values(out)).toEqual([null, null, 10, 10, 20, 20]);
  });

  it("keeps whitespace while the latest closed higher bar is still warming up", () => {
    const out = alignHigherSeries([htfRow(0, null), htfRow(1, "20")], six, HTF);
    expect(values(out)).toEqual([null, null, null, null, 20, 20]);
  });
});

describe("buildOverlays with chart timeframe", () => {
  const daily = response("EMA", { value: [[iso(0), "5"]] });
  const hourly: IndicatorResponse = {
    name: "EMA",
    timeframe: "60m",
    params: {},
    series: { value: [[iso(0), "5"]] },
  };

  it("draws a higher-timeframe overlay from completed bars and labels it", () => {
    const lines = buildOverlays(["EMA20"], { EMA20: daily }, BARS, "60m");
    expect(lines[0].title).toBe("EMA 20 1d");
    expect(values(lines[0].data)).toEqual([null, 5, 5, 5]);
  });

  it("skips an overlay on a lower timeframe than the chart", () => {
    expect(buildOverlays(["EMA20"], { EMA20: hourly }, BARS, "1d")).toEqual([]);
  });

  function values(pts: LinePoint[]) {
    return pts.map((p) => ("value" in p ? p.value : null));
  }
});

describe("buildPane", () => {
  it("returns null when no pane is selected", () => {
    expect(buildPane(null, undefined, BARS)).toBeNull();
  });

  it("returns null while the pane response is still loading", () => {
    expect(buildPane("RSI", undefined, BARS)).toBeNull();
  });

  it("builds RSI with 30/70 levels and a single line", () => {
    const rsi = response("RSI", { value: [[iso(1), "55"]] });
    const pane = buildPane("RSI", rsi, BARS);
    expect(pane).not.toBeNull();
    expect(pane?.levels).toEqual([30, 70]);
    expect(pane?.lines.map((l) => l.kind)).toEqual(["line"]);
  });

  it("builds MACD as a histogram plus MACD and signal lines", () => {
    const macd = response("MACD", {
      macd: [[iso(1), "1"]],
      signal: [[iso(1), "0.5"]],
      histogram: [[iso(1), "0.5"]],
    });
    const pane = buildPane("MACD", macd, BARS);
    expect(pane?.title).toBe("MACD 12/26/9");
    expect(pane?.levels).toEqual([]);
    expect(pane?.lines.map((l) => [l.key, l.kind])).toEqual([
      ["histogram", "histogram"],
      ["macd", "line"],
      ["signal", "line"],
    ]);
  });
});
