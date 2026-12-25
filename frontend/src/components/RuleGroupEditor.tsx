import type { FlowMetric } from "../api/orderflowStrategy";
import type { OrderFlowCondition, RuleCondition, StrategyDsl, ValidationIssue } from "../api/types";
import { FLOW_VERSION, newFlowCondition, unitText } from "../lib/orderflowRules";
import { MAX_CONDITIONS, MAX_DEPTH, addTo, canRemove, groupAt, removeAt } from "../lib/ruleTree";
import { CONDITIONS, conditionOf, newRule, operandChoices, setCondition, setOperand, type OperandChoice } from "../lib/strategyBuilder";
import { bumpVersion, fieldId, issuesFor, operandText, pathOf, setIn, type Path } from "../lib/strategyForm";
import { Button } from "./ui/Button";
import { FormField } from "./ui/FormField";
import { SelectField } from "./ui/SelectField";

interface Props {
  dsl: StrategyDsl;
  /** Where the group sits in the document: ["entry"], or ["entry", "conditions", 1] for a nested one. */
  path: Path;
  title: string;
  issues: ValidationIssue[];
  /** The order-flow figures, null while they are not known. */
  metrics: FlowMetric[] | null;
  /** Offer new order-flow rules. Rules that are already there can always be edited. */
  offerFlow: boolean;
  onChange: (next: StrategyDsl) => void;
}

const NUMBER = "__number__";
const COMPARE = CONDITIONS.filter((c) => !c.value.startsWith("cross_"));

/** A rule side: a price or an indicator from the list, or a number typed in. */
function OperandPicker({ id, label, value, choices, allowNumber, error, onChange }: {
  id?: string; label: string; value: string | { const: string }; choices: OperandChoice[]; allowNumber: boolean; error?: string;
  onChange: (next: string | { const: string }) => void;
}) {
  const isNumber = typeof value !== "string";
  const known = typeof value === "string" && choices.some((c) => c.value === value);
  const options = [
    ...choices.map((c) => ({ value: c.value, label: c.label })),
    ...(typeof value === "string" && !known ? [{ value, label: value === "" ? "Choose..." : `${value} (not defined)` }] : []),
    ...(allowNumber || isNumber ? [{ value: NUMBER, label: "A number..." }] : []),
  ];
  return (
    <div className="studio-operand">
      <SelectField id={isNumber ? undefined : id} label={label} value={isNumber ? NUMBER : value} options={options} error={isNumber ? undefined : error}
        onValueChange={(v) => onChange(v === NUMBER ? { const: isNumber ? value.const : "" } : v)} />
      {isNumber && (
        <FormField id={id} label={`${label} number`} value={value.const} inputMode="decimal" error={error}
          placeholder="e.g. 50" onValueChange={(v) => onChange({ const: v.trim() })} />
      )}
    </div>
  );
}

/** An order-flow figure from the list, its choices, and for a number what to compare it with. */
function FlowFields({ cond, base, metrics, err, onChange }: {
  cond: OrderFlowCondition; base: string; metrics: FlowMetric[]; err: (path: string) => string | undefined; onChange: (next: OrderFlowCondition) => void;
}) {
  const metric = metrics.find((m) => m.id === cond.metric);
  const options = metrics.map((m) => ({ value: m.id, label: m.label, group: m.group }));
  const unit = metric === undefined ? "" : unitText(metric);
  return (
    <div className="studio-flow">
      <SelectField id={fieldId(`${base}.metric`)} label="When" value={cond.metric} hint={metric?.help} error={err(`${base}.metric`)}
        options={metric === undefined ? [{ value: cond.metric, label: `${cond.metric} (not known)` }, ...options] : options}
        onValueChange={(v) => { const next = metrics.find((m) => m.id === v); if (next !== undefined) onChange(newFlowCondition(next)); }} />
      {metric?.params.map((p) => {
        const at = `${base}.params.${p.id}`;
        const value = cond.params[p.id];
        const set = (next: string | number) => onChange({ ...cond, params: { ...cond.params, [p.id]: next } });
        if (p.choices.length === 0) {
          return <FormField key={p.id} id={fieldId(at)} label={p.label} hint="In ounces; 0 for any" value={String(value ?? "")} inputMode="decimal" error={err(at)} onValueChange={(v) => set(v.trim())} />;
        }
        const known = p.choices.some((c) => c.value === value);
        return (
          <SelectField key={p.id} id={fieldId(at)} label={p.label} value={String(value ?? "")} error={err(at)}
            options={[...(known ? [] : [{ value: String(value ?? ""), label: "Choose..." }]), ...p.choices.map((c) => ({ value: String(c.value), label: c.label }))]}
            onValueChange={(v) => { const next = p.choices.find((c) => String(c.value) === v); if (next !== undefined) set(next.value); }} />
        );
      })}
      {metric?.kind === "number" && (
        <>
          <SelectField id={fieldId(`${base}.op`)} label="Condition" value={cond.op ?? ""} options={cond.op == null ? [{ value: "", label: "Choose..." }, ...COMPARE] : COMPARE}
            error={err(`${base}.op`)} onValueChange={(v) => onChange({ ...cond, op: v as OrderFlowCondition["op"] })} />
          <FormField id={fieldId(`${base}.value`)} label="Compared to" hint={unit === "" ? undefined : `In ${unit}`} value={cond.value ?? ""} inputMode="decimal"
            error={cond.value === "" ? "Type a number." : err(`${base}.value`)} onValueChange={(v) => onChange({ ...cond, value: v.trim() })} />
        </>
      )}
    </div>
  );
}

/** The rules of one group, and the groups inside it. Every edit gives back the whole document. */
export function RuleGroupEditor(props: Props) {
  const { dsl, path, title, issues, metrics, offerFlow, onChange } = props;
  const group = groupAt(dsl, path);
  if (group === null) return null;
  const err = (at: string) => issuesFor(issues, at).join(" ") || undefined;
  const choices = operandChoices(dsl);
  const depth = 1 + path.filter((key) => key === "conditions").length;
  const full = group.conditions.length >= MAX_CONDITIONS;
  const nested = depth > 1;
  const Head = nested ? "h4" : "h3";
  const op = pathOf(...path, "op");

  const row = (cond: Exclude<RuleCondition, { type: "group" }>, at: Path) => {
    const base = pathOf(...at);
    if (cond.type === "orderflow") {
      if (metrics === null) return <p className="ui-field-hint">Order-flow rule: {cond.metric.replace(/_/g, " ")}. The list of figures could not be read; the rule is kept as it is.</p>;
      return <FlowFields cond={cond} base={base} metrics={metrics} err={err} onChange={(next) => onChange(setIn(dsl, at, next))} />;
    }
    const opPath = `${base}.${cond.type === "compare" ? "op" : "direction"}`;
    return (
      <>
        <OperandPicker id={fieldId(`${base}.left`)} label="When" value={cond.left} choices={choices} allowNumber={false}
          error={err(`${base}.left`)} onChange={(v) => onChange(setOperand(dsl, at, "left", v))} />
        <SelectField id={fieldId(opPath)} label="Condition" value={conditionOf(cond)} options={CONDITIONS} error={err(opPath)}
          onValueChange={(v) => onChange(setCondition(dsl, at, v))} />
        <OperandPicker id={fieldId(`${base}.right`)} label="Compared to" value={cond.right} choices={choices} allowNumber
          error={err(`${base}.right`) ?? (typeof cond.right !== "string" && operandText(cond.right) === "" ? "Type a number." : undefined)}
          onChange={(v) => onChange(setOperand(dsl, at, "right", v))} />
      </>
    );
  };

  return (
    <>
      <div className="studio-section-head">
        <Head>{nested ? "Group" : title}</Head>
        <SelectField id={fieldId(op)} label="Match" value={group.op} options={[{ value: "AND", label: "All of these" }, { value: "OR", label: "Any of these" }]}
          onValueChange={(v) => onChange(setIn(dsl, [...path, "op"], v))} error={err(op)} />
        {nested && <Button variant="ghost" aria-label={`Remove ${title}`} disabled={!canRemove(dsl, path)} onClick={() => onChange(removeAt(dsl, path))}>Remove group</Button>}
      </div>
      {group.conditions.map((cond, index) => {
        const at = [...path, "conditions", index];
        const name = `${title} ${cond.type === "group" ? "group" : "rule"} ${index + 1}`;
        if (cond.type === "group") {
          return <div className="studio-group" key={index} role="group" aria-label={name}><RuleGroupEditor {...props} path={at} title={name} /></div>;
        }
        const own = issues.filter((i) => i.path === pathOf(...at)).map((i) => i.message.replace(/^Value error, /, "")).join(" ");
        return (
          <div className={`studio-rule${cond.type === "orderflow" ? " is-flow" : ""}`} key={index} role="group" aria-label={name}>
            {row(cond, at)}
            <Button variant="ghost" aria-label={`Remove ${name}`} disabled={!canRemove(dsl, at)} onClick={() => onChange(removeAt(dsl, at))}>Remove</Button>
            {own !== "" && <p className="ui-field-error" role="alert">{own}</p>}
          </div>
        );
      })}
      <div className="studio-leg-actions">
        <Button disabled={full} onClick={() => onChange(addTo(dsl, path, newRule(dsl)))}>Add rule</Button>
        {offerFlow && metrics !== null && metrics.length > 0 && (
          <Button disabled={full} onClick={() => onChange(bumpVersion(addTo(dsl, path, newFlowCondition(metrics[0])), FLOW_VERSION))}>Add order-flow rule</Button>
        )}
        {depth < MAX_DEPTH && (
          <Button disabled={full} title="Rules that are matched together, for example: any of these two"
            onClick={() => onChange(addTo(dsl, path, { type: "group", op: group.op === "AND" ? "OR" : "AND", conditions: [newRule(dsl)] }))}>Add group</Button>
        )}
      </div>
    </>
  );
}
