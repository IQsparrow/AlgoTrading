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
    return <p className="muted">No broker is available.</p>;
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
    <form className="paper-section conn-form" onSubmit={(e) => void onSubmit(e)} aria-label="Broker connection">
      <h3>{connection === null ? "Add a broker" : `Edit ${connection.label}`}</h3>
      {connection === null && (
        <label>
          Broker
          <select value={brokerId} onChange={(e) => pickBroker(e.target.value)} disabled={busy}>
            {brokers.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </select>
        </label>
      )}
      {broker.notes !== "" && <p className="muted small">{broker.notes}</p>}
      {broker.docs_url && (
        <p className="small">
          <a href={broker.docs_url} target="_blank" rel="noopener noreferrer">
            {broker.name} documentation
          </a>
        </p>
      )}
      <label>
        Label
        <input value={label} onChange={(e) => setLabel(e.target.value)} disabled={busy} />
      </label>
      {broker.fields.map((field) => {
        const saved = field.secret && (connection?.secrets_set.includes(field.name) ?? false);
        const options = choiceOptions(field);
        return (
          <label key={field.name}>
            <span>
              {field.label}
              {field.required ? " *" : ""}
              {saved && <span className="conn-saved"> saved, leave blank to keep</span>}
            </span>
            {options.length > 0 ? (
              <select
                value={inputs[field.name] ?? ""}
                onChange={(e) => setInputs({ ...inputs, [field.name]: e.target.value })}
                disabled={busy}
              >
                <option value="">Select...</option>
                {options.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
            ) : (
              <input
                type={field.secret ? "password" : "text"}
                autoComplete={field.secret ? "new-password" : "off"}
                value={inputs[field.name] ?? ""}
                onChange={(e) => setInputs({ ...inputs, [field.name]: e.target.value })}
                disabled={busy}
              />
            )}
            {field.help !== "" && <span className="small">{field.help}</span>}
          </label>
        );
      })}
      {problems.length > 0 && (
        <ul className="error conn-problems" role="alert">
          {problems.map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
      )}
      <div className="paper-actions">
        <button type="submit" disabled={busy}>
          {busy ? "Saving..." : "Save"}
        </button>
        <button type="button" onClick={onCancel} disabled={busy}>
          Cancel
        </button>
      </div>
    </form>
  );
}
