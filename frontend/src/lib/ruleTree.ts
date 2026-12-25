import type { RuleCondition, RuleGroup, StrategyDsl } from "../api/types";
import { setIn, type Path } from "./strategyForm";

/** Edits of the rule tree by path, so a rule in a nested group is edited like one at the top. */

/** The deepest group the rule document allows, counted from the entry or exit rules themselves. */
export const MAX_DEPTH = 4;
export const MAX_CONDITIONS = 20;

export function nodeAt(dsl: StrategyDsl, path: Path): RuleCondition | null {
  let node: unknown = dsl;
  for (const key of path) {
    if (node === null || typeof node !== "object") return null;
    node = (node as Record<string | number, unknown>)[key];
  }
  return (node as RuleCondition | undefined) ?? null;
}

export function groupAt(dsl: StrategyDsl, path: Path): RuleGroup | null {
  const node = nodeAt(dsl, path);
  return node?.type === "group" ? node : null;
}

export function addTo(dsl: StrategyDsl, group: Path, condition: RuleCondition): StrategyDsl {
  const found = groupAt(dsl, group);
  return found === null ? dsl : setIn(dsl, [...group, "conditions", found.conditions.length], condition);
}

/** Removes a rule or a group. A nested group left empty goes too; the last rule of a section stays. */
export function removeAt(dsl: StrategyDsl, path: Path): StrategyDsl {
  const group = path.slice(0, -2);
  const found = groupAt(dsl, group);
  if (found === null) return dsl;
  if (found.conditions.length > 1) {
    return setIn(dsl, [...group, "conditions"], found.conditions.filter((_, i) => i !== path[path.length - 1]));
  }
  return group.length > 1 ? removeAt(dsl, group) : dsl;
}

/** False for the only rule of a section: the document needs one. */
export function canRemove(dsl: StrategyDsl, path: Path): boolean {
  return removeAt(dsl, path) !== dsl;
}

/** Every rule that is not a group, in order. */
export function leaves(group: RuleGroup | null | undefined): Exclude<RuleCondition, RuleGroup>[] {
  return (group?.conditions ?? []).flatMap((c) => (c.type === "group" ? leaves(c) : [c]));
}
