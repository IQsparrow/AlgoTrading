import { describe, expect, it } from "vitest";
import type { Mt5IndicatorResponse } from "../api/mt5";
import type { Bar } from "./candles";
import { buildIndicatorLayers, checkParams, defaultParams, INDICATOR_DEFS, MAX_INDICATORS, newSpec, specLabel, specQuery, specSignature, type IndicatorSpec } from "./mt5Indicators";

const bars: Bar[] = [100, 101, 102, 103].map((t, i) => ({ time: t as Bar["time"], open: 1 + i, high: 2 + i, low: i, close: 1.5 + i, volume: 10 }));
const rows = (values: (string | null)[]): [string, string | null][] => values.map((v, i) => [new Date(bars[i].time * 1000).toISOString(), v]);
const response = (name: IndicatorSpec["name"], series: Record<string, (string | null)[]>): Mt5IndicatorResponse => ({
  name, timeframe: "M5", params: {}, series: Object.fromEntries(Object.entries(series).map(([k, v]) => [k, rows(v)])),
});

describe("indicator registry", () => {
  it("offers every indicator the app has, plus Bollinger Bands, Stochastic and SuperTrend", () => {
    expect(INDICATOR_DEFS.map((d) => d.name)).toEqual(["EMA", "SMA", "VWAP", "BBANDS", "SUPERTREND", "RSI", "MACD", "ATR", "STOCH"]);
    expect(defaultParams("MACD")).toEqual({ fast: 12, slow: 26, signal: 9 });
    expect(defaultParams("VWAP")).toEqual({});
  });

  it("makes new instances with their own ids, so several of one kind can be held", () => {
    const a = newSpec("EMA", []);
    const b = newSpec("EMA", [a]);
    expect(a.id).not.toBe(b.id);
    expect(newSpec("EMA", [a, b]).id).toBe("EMA-3");
    expect(a).toMatchObject({ visible: true, params: { period: 20 } });
    expect(MAX_INDICATORS).toBeGreaterThan(8);
  });

  it("checks parameters against the server's limits", () => {
    expect(checkParams("EMA", { period: 20 })).toBeNull();
    expect(checkParams("EMA", { period: 0 })).toMatch(/1 to 500/);
    expect(checkParams("EMA", { period: 2.5 })).toMatch(/whole number/);
    expect(checkParams("EMA", { period: Number.NaN })).toMatch(/whole number/);
    expect(checkParams("MACD", { fast: 26, slow: 12, signal: 9 })).toMatch(/below Slow/);
    expect(checkParams("BBANDS", { period: 20, mult: 11 })).toMatch(/1 to 10/);
  });

  it("labels and signs an instance by its parameters", () => {
    const spec = { ...newSpec("MACD", []), params: { fast: 5, slow: 9, signal: 3 } };
    expect(specLabel(spec)).toBe("MACD 5/9/3");
    expect(specLabel(newSpec("VWAP", []))).toBe("VWAP");
    expect(specQuery(spec)).toEqual({ fast: 5, slow: 9, signal: 3 });
    expect(specSignature(spec)).not.toBe(specSignature({ ...spec, params: { ...spec.params, fast: 6 } }));
  });
});

describe("indicator layers", () => {
  const ema = newSpec("EMA", []);
  const bb = newSpec("BBANDS", [ema]);
  const st = newSpec("SUPERTREND", [ema, bb]);
  const rsi = newSpec("RSI", []);
  const stoch = newSpec("STOCH", [rsi]);
  const macd = newSpec("MACD", [rsi, stoch]);
  const all: Record<string, Mt5IndicatorResponse> = {
    [ema.id]: response("EMA", { value: [null, "1.5", "2.5", "3.5"] }),
    [bb.id]: response("BBANDS", { upper: [null, "3", "4", "5"], middle: [null, "2", "3", "4"], lower: [null, "1", "2", "3"] }),
    [st.id]: response("SUPERTREND", { value: [null, "1", "1.2", "6"], direction: [null, "1", "1", "-1"] }),
    [rsi.id]: response("RSI", { value: [null, "40", "55", "70"] }),
    [stoch.id]: response("STOCH", { k: [null, "20", "30", "40"], d: [null, null, "25", "30"] }),
    [macd.id]: response("MACD", { macd: [null, "0.1", "0.2", "0.3"], signal: [null, null, "0.1", "0.2"], histogram: [null, null, "0.1", "0.1"] }),
  };

  it("draws overlays on the price pane and gives each oscillator a pane of its own", () => {
    const { overlays, panes } = buildIndicatorLayers([ema, bb, st, rsi, stoch, macd], all, bars);
    expect(overlays.map((o) => o.key)).toEqual([ema.id, `${bb.id}:upper`, `${bb.id}:middle`, `${bb.id}:lower`, `${st.id}:up`, `${st.id}:down`]);
    expect(panes.map((p) => p.id)).toEqual([rsi.id, stoch.id, macd.id]);
    expect(panes[0].levels).toEqual([30, 70]);
    expect(panes[1].levels).toEqual([20, 80]);
    expect(panes[2].lines.map((l) => l.key)).toEqual(["histogram", "macd", "signal"]);
    for (const line of [...overlays, ...panes.flatMap((p) => p.lines)]) expect(line.data).toHaveLength(bars.length);
  });

  it("splits SuperTrend into an up line and a down line by direction", () => {
    const { overlays } = buildIndicatorLayers([st], all, bars);
    const up = overlays.find((o) => o.key.endsWith(":up"))!;
    const down = overlays.find((o) => o.key.endsWith(":down"))!;
    expect(up.data.map((p) => ("value" in p ? p.value : null))).toEqual([null, 1, 1.2, null]);
    expect(down.data.map((p) => ("value" in p ? p.value : null))).toEqual([null, null, null, 6]);
  });

  it("skips hidden instances and instances whose answer has not arrived", () => {
    const hidden = { ...ema, visible: false };
    expect(buildIndicatorLayers([hidden], all, bars)).toEqual({ overlays: [], panes: [] });
    expect(buildIndicatorLayers([newSpec("SMA", [])], all, bars)).toEqual({ overlays: [], panes: [] });
  });

  it("never reaches past the last bar: a value for a later time is not drawn", () => {
    const longer = response("EMA", { value: [null, "1.5", "2.5", "3.5"] });
    longer.series.value.push(["2099-01-01T00:00:00Z", "9"]);
    const { overlays } = buildIndicatorLayers([ema], { [ema.id]: longer }, bars);
    expect(overlays[0].data).toHaveLength(bars.length);
    expect(JSON.stringify(overlays[0].data)).not.toContain("9");
  });
});
