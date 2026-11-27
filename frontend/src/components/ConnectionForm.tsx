import { useState, type FormEvent } from "react";
import type {
  BrokerConnection,
  BrokerInfo,
  CreateConnectionBody,
  UpdateConnectionBody,
} from "../api/connections";
import {
  buildCreateBody,
  buildPatchBody,
  choiceOptions,
  errorText,
  initialInputs,
  validateForm,
  type Inputs,
} from "../lib/connections";
import { Button } from "./ui/Button";
import { FormField } from "./ui/FormField";
import { SelectField } from "./ui/SelectField";

interface Props {
  brokers: BrokerInfo[];
  /** The connection being edited, or null to add one. */
  connection: BrokerConnection | null;
  onCreate: (body: CreateConnectionBody) => Promise<void>;
  onUpdate: (id: string, body: UpdateConnectionBody) => Promise<void>;
  onCancel: () => void;
}

/** Add or edit form, built from the broker's `fields`. A saved secret is never shown or prefilled. */
export function ConnectionForm({ brokers, connection, onCreate, onUpdate, onCancel }: Props) {
  const [brokerId, setBrokerId] = useState(connection?.broker_id ?? brokers[0]?.id ?? "");
  const broker = brokers.find((b) => b.id === brokerId);
  const [label, setLabel] = useState(connection?.label ?? "");
  const [inputs, setInputs] = useState<Inputs>(() =>
    broker ? initialInputs(broker, connection) : {},
  );
  const [problems, setProblems] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  if (broker === undefined) {
    return <p className="ui-field-hint">No broker is available.</p>;
  }

  function pickBroker(id: string) {
    const next = brokers.find((b) => b.id === id);
    setBrokerId(id);
    setInputs(next ? initialInputs(next, null) : {});
    setProblems([]);
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (broker === undefined) {
      return;
    }
    const found = validateForm(broker, label, inputs, connection);
    setProblems(found);
    if (found.length > 0) {
      return;
    }
    setBusy(true);
    try {
      if (connection === null) {
        await onCreate(buildCreateBody(broker, label, inputs));
      } else {
        await onUpdate(connection.id, buildPatchBody(broker, label, inputs, connection));
      }
    } catch (err) {
      setProblems([errorText(err)]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="conn-form" onSubmit={(e) => void onSubmit(e)} aria-label="Broker connection">
      {connection === null && (
        <SelectField label="Broker" value={brokerId} onValueChange={pickBroker} disabled={busy}
          options={brokers.map((b) => ({ value: b.id, label: b.name }))} />
      )}
      {broker.notes !== "" && <p className="ui-field-hint">{broker.notes}</p>}
      {broker.docs_url && (
        <p className="ui-field-hint">
          <a href={broker.docs_url} target="_blank" rel="noopener noreferrer">
            {broker.name} documentation
          </a>
        </p>
      )}
      <FormField label="Label" value={label} onValueChange={setLabel} disabled={busy} />
      {broker.fields.map((field) => {
        const saved = field.secret && (connection?.secrets_set.includes(field.name) ?? false);
        const options = choiceOptions(field);
        const name = `${field.label}${field.required ? " *" : ""}`;
        if (options.length > 0) {
          return (
            <SelectField key={field.name} label={name} value={inputs[field.name] ?? ""} disabled={busy}
              onValueChange={(v) => setInputs({ ...inputs, [field.name]: v })}
              options={[{ value: "", label: "Select..." }, ...options.map((o) => ({ value: o.value, label: o.label }))]} />
          );
        }
        return field.secret ? (
          <FormField key={field.name} secret saved={saved} label={name} hint={field.help || undefined} disabled={busy}
            onValueChange={(v) => setInputs({ ...inputs, [field.name]: v })} />
        ) : (
          <FormField key={field.name} label={name} hint={field.help || undefined} disabled={busy} autoComplete="off"
            value={inputs[field.name] ?? ""} onValueChange={(v) => setInputs({ ...inputs, [field.name]: v })} />
        );
      })}
      {problems.length > 0 && (
        <ul className="conn-problems" role="alert">
          {problems.map((p) => (
            <li key={p} className="ui-field-error">{p}</li>
          ))}
        </ul>
      )}
      <div className="ui-dialog-actions">
        <Button onClick={onCancel} disabled={busy}>Cancel</Button>
        <Button variant="primary" type="submit" busy={busy} busyLabel="Saving...">Save</Button>
      </div>
    </form>
  );
}
