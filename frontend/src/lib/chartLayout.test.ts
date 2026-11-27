import { describe, expect, it } from "vitest";
import type { Instrument } from "../api/types";
import {
  CHART_LAYOUT_KEY, CHART_LAYOUT_VERSION, DEFAULT_TIMEFRAMES, defaultLayout, loadChartLayout, paneLabel, saveChartLayout, setActive, setLayout, setPaneInstrument,
  setPaneTimeframe, setSyncCrosshair, visiblePanes,
} from "./chartLayout";

const inst = (id: string, over: Partial<Instrument> = {}): Instrument => ({ id, symbol: id.toUpperCase(), exchange: "NSE", segment: "IDX", name: `${id} name`, lot_size: 1, tick_size: "0.05", active: true, ...over });

function memory(raw?: string) {
  const data: Record<string, string> = raw === undefined ? {} : { [CHART_LAYOUT_KEY]: raw };
  return { data, getItem: (k: string) => data[k] ?? null, setItem: (k: string, v: string) => { data[k] = v; } };
}

describe("defaults", () => {
  it("starts with one chart, the first pane active, four slots with their own timeframes, no sync", () => {
    const s = defaultLayout();
    expect(s.layout).toBe(1);
    expect(s.active).toBe(0);
    expect(s.panes.map((p) => p.timeframe)).toEqual(DEFAULT_TIMEFRAMES);
    expect(s.panes.every((p) => p.instrument === null)).toBe(true);
    expect(s.syncCrosshair).toBe(false);
    expect(visiblePanes(s).map((p) => p.index)).toEqual([0]);
  });
});

describe("switching layouts", () => {
  it("shows two or four panes, and a new pane starts on the first pane's instrument at its own timeframe", () => {
    let s = setPaneInstrument(defaultLayout(), 0, inst("nifty"));
    s = setLayout(s, 4);
    expect(visiblePanes(s).map((p) => p.pane.instrument?.id)).toEqual(["nifty", "nifty", "nifty", "nifty"]);
    expect(visiblePanes(s).map((p) => p.pane.timeframe)).toEqual(DEFAULT_TIMEFRAMES);
  });

  it("keeps every pane's settings when the layout shrinks and grows again", () => {
    let s = setLayout(setPaneInstrument(defaultLayout(), 0, inst("nifty")), 4);
    s = setPaneInstrument(s, 2, inst("bank"));
    s = setPaneTimeframe(s, 3, "30m");
    const small = setLayout(s, 1);
    expect(visiblePanes(small)).toHaveLength(1);
    expect(small.panes[2]?.instrument?.id).toBe("bank");
    expect(small.panes[3]?.timeframe).toBe("30m");
    const back = setLayout(small, 4);
    expect(back.panes).toEqual(s.panes);
  });

  it("never overwrites a pane that already has an instrument", () => {
    let s = setPaneInstrument(setPaneInstrument(defaultLayout(), 0, inst("nifty")), 1, inst("bank"));
    s = setLayout(s, 2);
    expect(s.panes[1]?.instrument?.id).toBe("bank");
  });

  it("leaves empty panes empty when the first pane has no instrument either", () => {
    expect(setLayout(defaultLayout(), 2).panes[1]?.instrument).toBeNull();
  });

  it("moves the active pane to the first when its pane is no longer shown, and otherwise keeps it", () => {
    let s = setLayout(defaultLayout(), 4);
    s = setActive(s, 3);
    expect(setLayout(s, 2).active).toBe(0);
    expect(setLayout(s, 4).active).toBe(3);
    expect(setLayout(setActive(setLayout(defaultLayout(), 4), 1), 2).active).toBe(1);
  });
});

describe("active pane and pane settings", () => {
  it("activates only a shown pane", () => {
    const s = setLayout(defaultLayout(), 2);
    expect(setActive(s, 1).active).toBe(1);
    expect(setActive(s, 2)).toBe(s);
    expect(setActive(s, -1)).toBe(s);
    expect(setActive(s, 0.5)).toBe(s);
  });

  it("changes one pane's instrument or timeframe and nothing else", () => {
    const s = setLayout(setPaneInstrument(defaultLayout(), 0, inst("nifty")), 2);
    const next = setPaneTimeframe(setPaneInstrument(s, 1, inst("bank")), 1, "1m");
    expect(next.panes[0]).toEqual(s.panes[0]);
    expect(next.panes[1]).toEqual({ instrument: inst("bank"), timeframe: "1m" });
    expect(setPaneTimeframe(s, 9, "1m")).toBe(s);
  });

  it("toggles crosshair sync and labels panes by name", () => {
    expect(setSyncCrosshair(defaultLayout(), true).syncCrosshair).toBe(true);
    expect(paneLabel(1, { instrument: inst("bank"), timeframe: "5m" })).toBe("Chart 2: BANK 5m");
    expect(paneLabel(0, { instrument: null, timeframe: "1d" })).toBe("Chart 1: empty 1d");
  });
});

describe("storage", () => {
  it("round-trips the layout, active pane, panes and sync", () => {
    const store = memory();
    let s = setLayout(setPaneInstrument(defaultLayout(), 0, inst("nifty")), 4);
    s = setSyncCrosshair(setActive(setPaneTimeframe(s, 2, "30m"), 2), true);
    expect(saveChartLayout(store, s)).toBe(true);
    expect(JSON.parse(store.data[CHART_LAYOUT_KEY] as string).version).toBe(CHART_LAYOUT_VERSION);
    const back = loadChartLayout(store);
    expect(back.status).toBe("ok");
    expect(back.state).toEqual(s);
  });

  it("reports a refused write instead of throwing", () => {
    expect(saveChartLayout({ setItem: () => { throw new Error("quota"); } }, defaultLayout())).toBe(false);
  });

  it("gives the default layout when nothing is stored, for another version, or for broken data", () => {
    expect(loadChartLayout(memory())).toEqual({ state: defaultLayout(), status: "empty" });
    expect(loadChartLayout(memory(JSON.stringify({ version: 99, layout: 2, panes: [] }))).status).toBe("version");
    for (const raw of ["{not json", "null", "[]", "7", JSON.stringify({ version: CHART_LAYOUT_VERSION, layout: 3, panes: [] }), JSON.stringify({ version: CHART_LAYOUT_VERSION, layout: 2, panes: "no" })]) {
      expect(loadChartLayout(memory(raw))).toEqual({ state: defaultLayout(), status: "corrupt" });
    }
  });

  it("repairs a bad pane, a forex instrument, an unknown timeframe and an active pane that is not shown", () => {
    const raw = JSON.stringify({
      version: CHART_LAYOUT_VERSION, layout: 2, active: 3, syncCrosshair: "yes",
      panes: [
        { instrument: inst("nifty"), timeframe: "5m" },
        { instrument: inst("fx", { exchange: "FX", segment: "FX" }), timeframe: "7m" },
        null,
        { instrument: { id: 5 }, timeframe: "60m" },
      ],
    });
    const { state, status } = loadChartLayout(memory(raw));
    expect(status).toBe("ok");
    expect(state.active).toBe(0);
    expect(state.syncCrosshair).toBe(false);
    expect(state.panes[0]).toEqual({ instrument: inst("nifty"), timeframe: "5m" });
    expect(state.panes[1]).toEqual({ instrument: null, timeframe: DEFAULT_TIMEFRAMES[1] });
    expect(state.panes[2]).toEqual({ instrument: null, timeframe: DEFAULT_TIMEFRAMES[2] });
    expect(state.panes[3]).toEqual({ instrument: null, timeframe: "60m" });
  });
});
