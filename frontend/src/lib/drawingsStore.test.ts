import { describe, expect, it } from "vitest";
import { DRAWINGS_VERSION, MAX_DRAWINGS, announceDrawingsSaved, drawingsKey, onDrawingsSaved, isDrawing, loadDrawings, readDrawings, saveDrawings, type Drawing } from "./drawingsStore";

function memory(initial: Record<string, string> = {}) {
  const data = { ...initial };
  return {
    data,
    getItem: (k: string) => data[k] ?? null,
    setItem: (k: string, v: string) => { data[k] = v; },
    removeItem: (k: string) => { delete data[k]; },
  };
}

const sample: Drawing[] = [
  { id: "a", kind: "hline", price: "24000.50" },
  { id: "b", kind: "vline", time: 1_700_000_000 },
  { id: "c", kind: "trend", a: { time: 1_700_000_000, price: "100.00" }, b: { time: 1_700_003_600, price: "101.25" } },
  { id: "d", kind: "rect", a: { time: 1_700_000_000, price: "100.00" }, b: { time: 1_700_003_600, price: "99.00" } },
];

describe("key", () => {
  it("includes the version, the instrument and the timeframe", () => {
    expect(drawingsKey("i1", "5m")).toBe(`algo.drawings.v${DRAWINGS_VERSION}.i1.5m`);
    expect(drawingsKey("i1", "5m")).not.toBe(drawingsKey("i1", "15m"));
    expect(drawingsKey("i1", "5m")).not.toBe(drawingsKey("i2", "5m"));
  });
});

describe("save and load", () => {
  it("round-trips every kind, with prices kept as the exact strings", () => {
    const store = memory();
    const key = drawingsKey("i1", "5m");
    expect(saveDrawings(store, key, sample)).toBe(true);
    expect(JSON.parse(store.data[key] as string)).toMatchObject({ version: DRAWINGS_VERSION });
    expect(loadDrawings(store, key)).toEqual(sample);
    expect(loadDrawings(store, key)[0]).toMatchObject({ price: "24000.50" });
  });

  it("keeps each instrument and timeframe apart", () => {
    const store = memory();
    saveDrawings(store, drawingsKey("i1", "5m"), [sample[0] as Drawing]);
    saveDrawings(store, drawingsKey("i1", "1h"), [sample[1] as Drawing]);
    expect(loadDrawings(store, drawingsKey("i1", "5m")).map((d) => d.id)).toEqual(["a"]);
    expect(loadDrawings(store, drawingsKey("i1", "1h")).map((d) => d.id)).toEqual(["b"]);
    expect(loadDrawings(store, drawingsKey("i2", "5m"))).toEqual([]);
  });

  it("removes the key when the list is emptied", () => {
    const store = memory();
    const key = drawingsKey("i1", "5m");
    saveDrawings(store, key, sample);
    saveDrawings(store, key, []);
    expect(store.getItem(key)).toBeNull();
    expect(readDrawings(store, key).status).toBe("empty");
  });

  it("reports a refused write instead of throwing", () => {
    const full = { setItem: () => { throw new Error("quota"); }, removeItem: () => undefined };
    expect(saveDrawings(full, "k", sample)).toBe(false);
  });

  it("caps the list", () => {
    const store = memory();
    const many = Array.from({ length: MAX_DRAWINGS + 5 }, (_, i): Drawing => ({ id: `h${i}`, kind: "hline", price: "1.00" }));
    saveDrawings(store, "k", many);
    expect(loadDrawings(store, "k")).toHaveLength(MAX_DRAWINGS);
  });
});

describe("bad data", () => {
  const key = "k";
  it("reads another version as empty and says so", () => {
    const store = memory({ [key]: JSON.stringify({ version: DRAWINGS_VERSION + 1, drawings: sample }) });
    expect(readDrawings(store, key)).toEqual({ drawings: [], status: "version" });
    expect(readDrawings(memory({ [key]: JSON.stringify({ drawings: sample }) }), key).status).toBe("version");
  });
  it("reads broken or foreign JSON as empty", () => {
    for (const raw of ["{not json", "null", "[]", "42", JSON.stringify({ version: DRAWINGS_VERSION, drawings: "no" })]) {
      expect(readDrawings(memory({ [key]: raw }), key)).toEqual({ drawings: [], status: "corrupt" });
    }
  });
  it("drops bad single drawings and keeps the good ones", () => {
    const bad = [
      { id: "", kind: "hline", price: "1.00" },
      { id: "x", kind: "hline", price: 12.5 },
      { id: "x", kind: "hline", price: "abc" },
      { id: "x", kind: "vline", time: "soon" },
      { id: "x", kind: "vline", time: Number.NaN },
      { id: "x", kind: "trend", a: { time: 1, price: "1.00" } },
      { id: "x", kind: "fib", a: 1 },
      null,
      "text",
    ];
    const store = memory({ [key]: JSON.stringify({ version: DRAWINGS_VERSION, drawings: [...bad, sample[0]] }) });
    expect(readDrawings(store, key)).toEqual({ drawings: [sample[0]], status: "ok" });
    for (const d of bad) expect(isDrawing(d)).toBe(false);
  });
});

describe("saved notices between panes", () => {
  it("tells listeners which key was saved and by whom, until they leave", () => {
    const seen: string[] = [];
    const off = onDrawingsSaved((key, origin) => seen.push(`${key}@${origin}`));
    announceDrawingsSaved("k1", "pane-a");
    off();
    announceDrawingsSaved("k2", "pane-a");
    expect(seen).toEqual(["k1@pane-a"]);
  });
});
