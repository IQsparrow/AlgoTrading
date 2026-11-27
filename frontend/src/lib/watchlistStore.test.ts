import { describe, expect, it } from "vitest";
import type { Instrument } from "../api/types";
import {
  MAX_ITEMS, MAX_LISTS, WATCHLIST_KEY, WATCHLIST_VERSION, activeList, addItem, createList, defaultState, deleteList, isForex, loadWatchlists, moveItem, nameProblem,
  removeItem, renameList, saveWatchlists, seedState, setActive, type WatchlistState,
} from "./watchlistStore";

const inst = (id: string, over: Partial<Instrument> = {}): Instrument => ({
  id, symbol: id.toUpperCase(), exchange: "NSE", segment: "EQ", name: `${id} name`, lot_size: 1, tick_size: "0.05", active: true, ...over,
});

function memory(initial?: string) {
  const data: Record<string, string> = initial === undefined ? {} : { [WATCHLIST_KEY]: initial };
  return { data, getItem: (k: string) => data[k] ?? null, setItem: (k: string, v: string) => { data[k] = v; } };
}

function ok(edit: ReturnType<typeof createList>): WatchlistState {
  if (!edit.ok) throw new Error(edit.error);
  return edit.state;
}

describe("first use", () => {
  it("starts with one empty list that is active and not yet seeded", () => {
    const s = defaultState();
    expect(s.lists).toHaveLength(1);
    expect(s.lists[0]?.name).toBe("My watchlist");
    expect(s.activeId).toBe(s.lists[0]?.id);
    expect(s.seeded).toBe(false);
    expect(loadWatchlists(memory()).status).toBe("empty");
  });

  it("fills the default list once and never refills it after the user empties it", () => {
    const seeded = seedState(defaultState(), [inst("a"), inst("b"), inst("fx", { exchange: "FX", segment: "FX" })]);
    expect(activeList(seeded).items.map((i) => i.id)).toEqual(["a", "b"]);
    const emptied = removeItem(removeItem(seeded, seeded.activeId, "a"), seeded.activeId, "b");
    expect(seedState(emptied, [inst("c")])).toBe(emptied);
  });

  it("caps the seed at five instruments", () => {
    const many = Array.from({ length: 9 }, (_, i) => inst(`i${i}`));
    expect(activeList(seedState(defaultState(), many)).items).toHaveLength(5);
  });
});

describe("lists", () => {
  it("creates a list, makes it active, trims and collapses the name", () => {
    const s = ok(createList(defaultState(), "  Bank   stocks "));
    expect(s.lists.map((l) => l.name)).toEqual(["My watchlist", "Bank stocks"]);
    expect(activeList(s).name).toBe("Bank stocks");
    expect(s.seeded).toBe(true);
  });

  it("refuses an empty, too long or duplicate name, whatever the case", () => {
    const s = defaultState();
    expect(nameProblem(s, "  ")).toBe("Name the list.");
    expect(nameProblem(s, "x".repeat(41))).toContain("40 characters");
    expect(createList(s, "MY WATCHLIST")).toEqual({ ok: false, error: "A list with this name already exists." });
  });

  it("limits how many lists there can be", () => {
    let s = defaultState();
    for (let i = 1; i < MAX_LISTS; i += 1) s = ok(createList(s, `List ${i}`));
    expect(createList(s, "One too many").ok).toBe(false);
  });

  it("renames a list, allowing its own name and refusing another list's", () => {
    const a = defaultState();
    const b = ok(createList(a, "Second"));
    const id = b.lists[1]?.id as string;
    expect(ok(renameList(b, id, "Second")).lists[1]?.name).toBe("Second");
    expect(ok(renameList(b, id, "Renamed")).lists[1]?.name).toBe("Renamed");
    expect(renameList(b, id, "my watchlist").ok).toBe(false);
  });

  it("deletes a list and moves the active one to a remaining list", () => {
    const b = ok(createList(defaultState(), "Second"));
    const removed = deleteList(b, b.activeId);
    expect(removed.lists.map((l) => l.name)).toEqual(["My watchlist"]);
    expect(removed.activeId).toBe(removed.lists[0]?.id);
  });

  it("keeps the active list when another list is deleted", () => {
    const b = ok(createList(defaultState(), "Second"));
    const first = b.lists[0]?.id as string;
    expect(deleteList(b, first).activeId).toBe(b.activeId);
  });

  it("leaves a fresh empty list when the last one is deleted, and does not reseed it", () => {
    const s = defaultState();
    const after = deleteList(s, s.activeId);
    expect(after.lists).toHaveLength(1);
    expect(after.lists[0]?.items).toEqual([]);
    expect(after.lists[0]?.id).not.toBe(s.lists[0]?.id);
    expect(after.seeded).toBe(true);
  });

  it("chooses the active list only among existing ones", () => {
    const b = ok(createList(defaultState(), "Second"));
    const first = b.lists[0]?.id as string;
    expect(setActive(b, first).activeId).toBe(first);
    expect(setActive(b, "nope")).toBe(b);
  });
});

describe("items", () => {
  const base = defaultState();
  const id = base.activeId;

  it("adds in order and refuses a duplicate", () => {
    const s = ok(addItem(ok(addItem(base, id, inst("a"))), id, inst("b")));
    expect(activeList(s).items.map((i) => i.id)).toEqual(["a", "b"]);
    expect(addItem(s, id, inst("a"))).toEqual({ ok: false, error: "A is already in My watchlist." });
  });

  it("never takes a forex pair", () => {
    const fx = inst("eurusd", { exchange: "FX", segment: "FX" });
    expect(addItem(base, id, fx)).toEqual({ ok: false, error: "Forex pairs live in the forex workspace, not in this watchlist." });
    expect(isForex({ segment: "forex" })).toBe(true);
    expect(isForex({ exchange: "NSE", segment: "EQ" })).toBe(false);
  });

  it("stops at the size limit and on an unknown list", () => {
    let s = base;
    for (let i = 0; i < MAX_ITEMS; i += 1) s = ok(addItem(s, id, inst(`i${i}`)));
    expect(addItem(s, id, inst("over")).ok).toBe(false);
    expect(addItem(base, "nope", inst("a")).ok).toBe(false);
  });

  it("removes one instrument", () => {
    const s = ok(addItem(ok(addItem(base, id, inst("a"))), id, inst("b")));
    expect(activeList(removeItem(s, id, "a")).items.map((i) => i.id)).toEqual(["b"]);
    expect(activeList(removeItem(s, id, "zzz")).items).toHaveLength(2);
  });

  it("reorders one place at a time and stops at the ends", () => {
    let s = base;
    for (const n of ["a", "b", "c"]) s = ok(addItem(s, id, inst(n)));
    const order = (x: WatchlistState) => activeList(x).items.map((i) => i.id).join("");
    expect(order(moveItem(s, id, "c", -1))).toBe("acb");
    expect(order(moveItem(s, id, "a", 1))).toBe("bac");
    expect(order(moveItem(s, id, "a", -1))).toBe("abc");
    expect(order(moveItem(s, id, "c", 1))).toBe("abc");
    expect(order(moveItem(s, id, "missing", 1))).toBe("abc");
  });

  it("keeps the lists independent", () => {
    const b = ok(createList(base, "Second"));
    const withA = ok(addItem(b, b.activeId, inst("a")));
    expect(withA.lists[0]?.items).toEqual([]);
    expect(withA.lists[1]?.items).toHaveLength(1);
  });
});

describe("save and load", () => {
  it("round-trips lists, order, the active list and the seeded flag", () => {
    const store = memory();
    let s = ok(createList(defaultState(), "Second"));
    s = ok(addItem(s, s.activeId, inst("a")));
    s = ok(addItem(s, s.activeId, inst("b")));
    s = moveItem(s, s.activeId, "b", -1);
    expect(saveWatchlists(store, s)).toBe(true);
    expect(JSON.parse(store.data[WATCHLIST_KEY] as string).version).toBe(WATCHLIST_VERSION);
    const back = loadWatchlists(store);
    expect(back.status).toBe("ok");
    expect(back.state).toEqual(s);
  });

  it("reports a refused write instead of throwing", () => {
    expect(saveWatchlists({ setItem: () => { throw new Error("quota"); } }, defaultState())).toBe(false);
  });

  it("gives the default list for another version and says so", () => {
    const r = loadWatchlists(memory(JSON.stringify({ version: WATCHLIST_VERSION + 1, lists: [{ id: "x", name: "X", items: [] }], activeId: "x" })));
    expect(r.status).toBe("version");
    expect(r.state.lists[0]?.name).toBe("My watchlist");
    expect(loadWatchlists(memory(JSON.stringify({ lists: [] }))).status).toBe("version");
  });

  it("gives the default list for broken or unusable data", () => {
    for (const raw of ["{not json", "null", "[]", "7", JSON.stringify({ version: WATCHLIST_VERSION, lists: "no" }), JSON.stringify({ version: WATCHLIST_VERSION, lists: [] }),
      JSON.stringify({ version: WATCHLIST_VERSION, lists: [{ id: "", name: "x" }, { name: "no id" }, null] })]) {
      const r = loadWatchlists(memory(raw));
      expect(r.status).toBe("corrupt");
      expect(r.state.lists).toHaveLength(1);
      expect(activeList(r.state).items).toEqual([]);
    }
  });

  it("drops bad and duplicate items and forex pairs, and repairs a missing active list", () => {
    const raw = JSON.stringify({
      version: WATCHLIST_VERSION, activeId: "gone", seeded: true,
      lists: [
        { id: "a", name: " First  list ", items: [inst("n1"), inst("n1"), { id: 5 }, null, { id: "x", symbol: "X" }, inst("fx", { exchange: "FX", segment: "FX" }), inst("n2")] },
        { id: "a", name: "Duplicate id", items: [] },
        { id: "b", name: "  ", items: [] },
      ],
    });
    const r = loadWatchlists(memory(raw));
    expect(r.status).toBe("ok");
    expect(r.state.lists.map((l) => [l.id, l.name])).toEqual([["a", "First list"]]);
    expect(r.state.lists[0]?.items.map((i) => i.id)).toEqual(["n1", "n2"]);
    expect(r.state.activeId).toBe("a");
    expect(r.state.seeded).toBe(true);
  });
});
