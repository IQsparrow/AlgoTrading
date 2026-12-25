import { describe, expect, it } from "vitest";
import type { RuleCondition, StrategyDsl } from "../api/types";
import { blankDsl } from "./strategyBuilder";
import { addTo, canRemove, groupAt, leaves, nodeAt, removeAt } from "./ruleTree";

const rule = (value: string): RuleCondition => ({ type: "compare", left: "close", op: ">", right: { const: value } });
const nested = (): StrategyDsl => ({
  ...blankDsl(),
  entry: { type: "group", op: "AND", conditions: [rule("1"), { type: "group", op: "OR", conditions: [rule("2"), { type: "group", op: "AND", conditions: [rule("3")] }] }] },
});

describe("rule tree", () => {
  it("finds a node at any depth and nothing where there is none", () => {
    const dsl = nested();
    expect(nodeAt(dsl, ["entry", "conditions", 1, "conditions", 0])).toEqual(rule("2"));
    expect(groupAt(dsl, ["entry", "conditions", 0])).toBeNull();
    expect(nodeAt(dsl, ["short_entry", "conditions", 0])).toBeNull();
    expect(nodeAt(dsl, ["entry", "conditions", 9])).toBeNull();
  });

  it("adds to the group asked for and leaves the old document as it was", () => {
    const dsl = nested();
    const next = addTo(dsl, ["entry", "conditions", 1], rule("4"));
    expect(leaves(next.entry)).toEqual(["1", "2", "3", "4"].map(rule));
    expect(leaves(dsl.entry)).toHaveLength(3);
    expect(addTo(dsl, ["short_entry"], rule("4"))).toBe(dsl);
  });

  it("takes an emptied group away, but keeps the last rule of a section", () => {
    const deep = ["entry", "conditions", 1, "conditions", 1, "conditions", 0];
    const next = removeAt(nested(), deep);
    expect(next.entry.conditions[1]).toEqual({ type: "group", op: "OR", conditions: [rule("2")] });
    const less = removeAt(next, ["entry", "conditions", 1, "conditions", 0]);
    expect(less.entry.conditions).toEqual([rule("1")]);
    expect(canRemove(less, ["entry", "conditions", 0])).toBe(false);
    expect(removeAt(less, ["entry", "conditions", 0])).toBe(less);
    expect(canRemove(nested(), ["entry", "conditions", 1])).toBe(true);
  });
});
