import { describe, expect, it } from "vitest";
import { backtestOnlyFeatures } from "./legs";
import { breakoutOf, breakoutSummary, patchBreakout, setBreakout } from "./premiumBreakout";
import { addIndicator, blankDsl, setShortRules } from "./strategyBuilder";
import { addOptionSelector } from "./strategyForm";

describe("premium breakout", () => {
  it("replaces what it cannot be combined with and sets a premium stop", () => {
    const before = addOptionSelector(setShortRules(addIndicator(blankDsl(), "EMA"), true));
    const dsl = setBreakout(before, true);
    expect(dsl.dsl_schema_version).toBe("1.8");
    expect([dsl.option, dsl.short_entry, dsl.short_exit, dsl.indicators]).toEqual([undefined, undefined, undefined, []]);
    expect(dsl.risk.stop_loss).toEqual({ method: "percent", value: "30" });
    expect(backtestOnlyFeatures(dsl)).toEqual(["an option premium breakout"]);
    expect(before.option).toBeDefined();
  });

  it("brings blank rules back when it is removed", () => {
    const dsl = setBreakout(setBreakout(blankDsl(), true), false);
    expect(breakoutOf(dsl)).toBeNull();
    expect(dsl.dsl_schema_version).toBe("1.4");
    expect(dsl.entry.conditions).toEqual([{ type: "compare", left: "close", op: ">", right: { const: "" } }]);
  });

  it("changes one value and describes the rule", () => {
    const dsl = patchBreakout(setBreakout(blankDsl(), true), { sides: "PE", strike_offset: 1 });
    const block = breakoutOf(dsl);
    expect(block && breakoutSummary(block)).toBe("Buy the put that rises 10 points above its 09:45 premium · 1 strike out of the money · next week");
  });
});
