import { describe, expect, it } from "vitest";
import { forSide } from "./strategyMarket";

const list = [
  { id: "o", markets: ["india" as const] }, { id: "f", markets: ["forex" as const] },
  { id: "b", markets: ["india" as const, "forex" as const] }, { id: "old" },
];

describe("forSide", () => {
  it("leaves out what only the other side can use, and keeps the one in use", () => {
    expect(forSide(list, "forex").map((s) => s.id)).toEqual(["f", "b", "old"]);
    expect(forSide(list, "india").map((s) => s.id)).toEqual(["o", "b", "old"]);
    expect(forSide(list, "forex", "o").map((s) => s.id)).toEqual(["o", "f", "b", "old"]);
  });
});
