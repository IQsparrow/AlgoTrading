import { describe, expect, it } from "vitest";
import type { ImporterInfo } from "../api/strategyImport";
import { CONFIDENCE, acceptFor, byteLength, defaultKind, defaultMarket, fileProblem, sizeText, summaryRows } from "./strategyImport";

const importer = (over: Partial<ImporterInfo> = {}): ImporterInfo => ({
  id: "signal_list", name: "Signal list", kinds: ["csv"], markets: ["india", "forex"], help: "", uses_ai: false, max_bytes: 20_000, example: "", ...over,
});

describe("confidence labels", () => {
  it("names every level the way the contract does", () => {
    expect(CONFIDENCE.exact.label).toBe("Exact copy");
    expect(CONFIDENCE.high.label).toBe("High");
    expect(CONFIDENCE.medium.label).toBe("Medium");
    expect(CONFIDENCE.low.label).toBe("Low — rules not known");
    expect(CONFIDENCE.none.label).toBe("No draft");
  });
});

describe("importer defaults", () => {
  it("uses the only kind, and prefers the Indian market when offered", () => {
    expect(defaultKind(importer({ kinds: ["json"] }))).toBe("json");
    expect(defaultKind(importer({ kinds: ["text", "csv"] }))).toBe("text");
    expect(defaultMarket(importer())).toBe("india");
    expect(defaultMarket(importer({ markets: ["forex"] }))).toBe("forex");
  });

  it("limits the file picker to the kind's extension", () => {
    expect(acceptFor("json")).toContain(".json");
    expect(acceptFor("csv")).toContain(".csv");
    expect(acceptFor("text")).toContain(".txt");
  });
});

describe("size and file checks", () => {
  it("writes sizes plainly", () => {
    expect(sizeText(512)).toBe("512 bytes");
    expect(sizeText(20_000)).toBe("20 KB");
    expect(sizeText(1100)).toBe("1 KB");
  });

  it("counts UTF-8 bytes, not characters", () => {
    expect(byteLength("abc")).toBe(3);
    expect(byteLength("₹")).toBe(3);
  });

  it("refuses a file over the limit or with the wrong extension, and accepts a good one", () => {
    expect(fileProblem({ name: "s.csv", size: 30_000 }, importer(), "csv")).toBe("This file is 29 KB; the limit is 20 KB.");
    expect(fileProblem({ name: "s.json", size: 100 }, importer(), "csv")).toBe("Choose a .csv file for CSV content.");
    expect(fileProblem({ name: "S.CSV", size: 100 }, importer(), "csv")).toBeNull();
    expect(fileProblem({ name: "noext", size: 100 }, importer(), "csv")).toBeNull();
  });
});

describe("summary rows", () => {
  it("labels scalars, joins lists, flattens objects and writes times in IST", () => {
    const rows = summaryRows({
      rows: 12, signals: 10, skipped_rows: 0, by_action: { ENTER_LONG: 4, EXIT: 6 }, first_ts: "2026-11-02T03:45:00Z", sides: ["long", "short"],
      sessions: { timezone: "IST", earliest_entry: "09:20" }, extra_key: "x", empty: null,
    });
    const by = Object.fromEntries(rows.map((r) => [r.label, r.value]));
    expect(by["Rows read"]).toBe("12");
    expect(by["By action"]).toBe("Enter long 4 · Exit 6");
    expect(by["First signal (IST)"]).toContain("02 Nov 2026");
    expect(by["First signal (IST)"]).toContain("09:15");
    expect(by.Sides).toBe("long, short");
    expect(by.Sessions).toBe("Timezone IST · Earliest entry 09:20");
    expect(by["Extra key"]).toBe("x");
    expect(by.Empty).toBe("--");
  });

  it("gives no rows for an empty summary", () => {
    expect(summaryRows({})).toEqual([]);
  });
});
