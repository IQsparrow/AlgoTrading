// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it } from "vitest";
import type { StrategyDsl, ValidationIssue } from "../api/types";
import { blankDsl } from "../lib/strategyBuilder";
import { FLOW_METRICS } from "../test/flowMetrics";
import { StrategyForm } from "./StrategyForm";

const seen: { dsl: StrategyDsl } = { dsl: blankDsl() };
function Form({ start = blankDsl(), offer = true, known = true, issues = [] }: { start?: StrategyDsl; offer?: boolean; known?: boolean; issues?: ValidationIssue[] }) {
  const [dsl, setDsl] = useState(start);
  seen.dsl = dsl;
  return <StrategyForm dsl={dsl} issues={issues} onChange={setDsl} metrics={known ? FLOW_METRICS : null} offerFlow={offer} />;
}
afterEach(cleanup);

const section = (name = "Entry rules (long)") => within(screen.getByRole("region", { name }));
const press = (within_: ReturnType<typeof within>, name: string) => fireEvent.click(within_.getByRole("button", { name }));
const set = (within_: ReturnType<typeof within>, label: string, value: string) => fireEvent.change(within_.getByLabelText(label), { target: { value } });

describe("Rule groups and order-flow rules", () => {
  it("builds nested AND and OR groups with order-flow rules, and no code is typed", () => {
    render(<Form />);
    press(section(), "Add order-flow rule");
    const flow = within(screen.getByRole("group", { name: "Entry rules (long) rule 2" }));
    set(flow, "When", "volume_percentile");
    set(flow, "Compared with", "20");
    set(flow, "Condition", ">=");
    set(flow, "Compared to", "80");
    press(section(), "Add group");
    const group = within(screen.getByRole("group", { name: "Entry rules (long) group 3" }));
    expect((group.getByLabelText("Match") as HTMLSelectElement).value).toBe("OR"); // the other way round than its parent
    press(group, "Add order-flow rule");
    const wall = within(screen.getByRole("group", { name: "Entry rules (long) group 3 rule 2" }));
    set(wall, "When", "stacked_imbalance");
    set(wall, "Side", "SELL");
    set(wall, "Smallest quantity", "0.5");
    expect(wall.queryByLabelText("Compared to")).toBeNull(); // a yes or no figure
    press(group, "Add group");
    expect(seen.dsl.dsl_schema_version).toBe("1.7");
    expect(seen.dsl.entry).toEqual({ type: "group", op: "AND", conditions: [
      { type: "compare", left: "close", op: ">", right: { const: "" } },
      { type: "orderflow", metric: "volume_percentile", params: { bars: 20 }, op: ">=", value: "80" },
      { type: "group", op: "OR", conditions: [
        { type: "compare", left: "close", op: ">", right: { const: "" } },
        { type: "orderflow", metric: "stacked_imbalance", params: { side: "SELL", row: 10, ratio: 3, min_qty: "0.5" } },
        { type: "group", op: "AND", conditions: [{ type: "compare", left: "close", op: ">", right: { const: "" } }] },
      ] },
    ] });
    expect(screen.getByText("OrderFlow only")).toBeTruthy();
  });

  it("edits and removes inside a group; a group goes with its last rule", () => {
    render(<Form />);
    press(section(), "Add group");
    const inner = () => within(screen.getByRole("group", { name: "Entry rules (long) group 2" }));
    set(inner(), "Compared to number", "42");
    expect(seen.dsl.entry.conditions[1]).toMatchObject({ conditions: [{ right: { const: "42" } }] });
    set(inner(), "Condition", "cross_below");
    expect(seen.dsl.entry.conditions[1]).toMatchObject({ conditions: [{ type: "crossover", direction: "below" }] });
    press(section(), "Remove Entry rules (long) group 2 rule 1");
    expect(seen.dsl.entry.conditions).toHaveLength(1);
    expect((section().getByRole("button", { name: "Remove Entry rules (long) rule 1" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("stops at the depth the document allows", () => {
    render(<Form />);
    let name = "Entry rules (long)";
    press(section(), "Add group");
    for (const step of [" group 2", " group 2", " group 2"]) {
      name += step;
      const group = within(screen.getByRole("group", { name }));
      const add = group.queryAllByRole("button", { name: "Add group" });
      if (add.length > 0) fireEvent.click(add[add.length - 1]);
    }
    const deepest = within(screen.getByRole("group", { name }));
    expect(deepest.queryByRole("button", { name: "Add group" })).toBeNull();
  });

  it("puts a message from the check at its own field", () => {
    const start = blankDsl();
    start.entry.conditions = [{ type: "group", op: "OR", conditions: [{ type: "orderflow", metric: "wall_distance", params: { side: "BID", min_score: 0 }, op: ">", value: "-1" }] }];
    render(<Form start={start} issues={[{ path: "entry.conditions[0].conditions[0].value", message: "must be from 0 to 1000000" }, { path: "entry.conditions[0].conditions[0]", message: "an order-flow condition requires dsl_schema_version 1.7" }]} />);
    const rule = within(screen.getByRole("group", { name: "Entry rules (long) group 1 rule 1" }));
    expect(rule.getByLabelText("Compared to").getAttribute("aria-invalid")).toBe("true");
    expect(rule.getByText("must be from 0 to 1000000")).toBeTruthy();
    expect(rule.getByText("an order-flow condition requires dsl_schema_version 1.7")).toBeTruthy();
  });

  it("offers order flow only where asked, and keeps a rule it cannot describe", () => {
    const start = blankDsl();
    start.entry.conditions.push({ type: "orderflow", metric: "delta", params: {}, op: ">", value: "1" });
    const { unmount } = render(<Form offer={false} />);
    expect(screen.queryByRole("button", { name: "Add order-flow rule" })).toBeNull();
    unmount();
    render(<Form start={start} known={false} />);
    expect(screen.getByText(/Order-flow rule: delta. The list of figures could not be read/)).toBeTruthy();
    expect(seen.dsl).toEqual(start);
  });
});
