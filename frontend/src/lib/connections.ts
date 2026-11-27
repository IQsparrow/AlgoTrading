import { ApiError } from "../api/client";
import type {
  BrokerChoice,
  BrokerConnection,
  BrokerField,
  BrokerInfo,
  CheckResult,
  CreateConnectionBody,
  LiveStatus,
  UpdateConnectionBody,
} from "../api/connections";
import { formatAsOf } from "./market";

export type Inputs = Record<string, string>;
export type Tone = "ok" | "error";

/** Callback of the broker login redirect lands here so the result is visible. */
export function initialViewFor(search: string): "connections" | null {
  return new URLSearchParams(search).has("flattrade") ? "connections" : null;
}

export function choiceOptions(field: BrokerField): { value: string; label: string }[] {
  return (field.choices ?? []).map((choice: BrokerChoice) =>
    typeof choice === "string"
      ? { value: choice, label: choice }
      : { value: choice.value, label: choice.label ?? choice.value },
  );
}

/** Non-secret fields start from the saved config; a secret always starts empty. */
export function initialInputs(broker: BrokerInfo, connection: BrokerConnection | null): Inputs {
  const inputs: Inputs = {};
  for (const field of broker.fields) {
    inputs[field.name] = field.secret ? "" : (connection?.config[field.name] ?? "");
  }
  return inputs;
}

/** What is wrong with the form, in plain words. A saved secret satisfies "required". */
export function validateForm(
  broker: BrokerInfo,
  label: string,
  inputs: Inputs,
  connection: BrokerConnection | null,
): string[] {
  const problems: string[] = [];
  if (label.trim() === "") {
    problems.push("Label is required.");
  }
  for (const field of broker.fields) {
    const empty = (inputs[field.name] ?? "").trim() === "";
    const kept = field.secret && (connection?.secrets_set.includes(field.name) ?? false);
    if (field.required && empty && !kept) {
      problems.push(`${field.label} is required.`);
    }
  }
  return problems;
}

/** Only filled-in fields are sent on create. */
export function buildCreateBody(
  broker: BrokerInfo,
  label: string,
  inputs: Inputs,
): CreateConnectionBody {
  const values: Record<string, string> = {};
  for (const field of broker.fields) {
    const value = (inputs[field.name] ?? "").trim();
    if (value !== "") {
      values[field.name] = value;
    }
  }
  return { broker_id: broker.id, label: label.trim(), values };
}

/**
 * A secret left blank is omitted so the saved one is kept. A non-secret is sent only when it
 * changed; an emptied one is sent as "" to clear it.
 */
export function buildPatchBody(
  broker: BrokerInfo,
  label: string,
  inputs: Inputs,
  connection: BrokerConnection,
): UpdateConnectionBody {
  const values: Record<string, string> = {};
  for (const field of broker.fields) {
    const value = (inputs[field.name] ?? "").trim();
    if (field.secret) {
      if (value !== "") {
        values[field.name] = value;
      }
    } else if (value !== (connection.config[field.name] ?? "")) {
      values[field.name] = value;
    }
  }
  const body: UpdateConnectionBody = {};
  if (label.trim() !== connection.label) {
    body.label = label.trim();
  }
  if (Object.keys(values).length > 0) {
    body.values = values;
  }
  return body;
}

/** The 422 `details.problems` list as lines; tolerates strings, {field,message} and a map. */
export function problemLines(details: unknown): string[] {
  if (typeof details !== "object" || details === null || !("problems" in details)) {
    return [];
  }
  const problems = (details as { problems: unknown }).problems;
  if (Array.isArray(problems)) {
    return problems.map((item) => {
      if (typeof item === "string") {
        return item;
      }
      if (typeof item === "object" && item !== null) {
        const { field, message } = item as { field?: unknown; message?: unknown };
        const text = typeof message === "string" ? message : JSON.stringify(item);
        return typeof field === "string" ? `${field}: ${text}` : text;
      }
      return String(item);
    });
  }
  if (typeof problems === "object" && problems !== null) {
    return Object.entries(problems).map(([field, message]) => `${field}: ${String(message)}`);
  }
  return [];
}

/** One message for any failed call; owner-only routes answer 403 FORBIDDEN. */
export function errorText(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.code === "FORBIDDEN") {
      return "Only the owner can do this.";
    }
    const lines = problemLines(err.details);
    return lines.length > 0 ? `${err.message} ${lines.join(" ")}` : err.message;
  }
  return err instanceof Error ? err.message : "Unexpected error";
}

export function checkOutcome(result: CheckResult): { tone: Tone; text: string } {
  const reach = result.live
    ? "The broker answered."
    : "Checked from the saved values only; the broker was not contacted.";
  return { tone: result.ok ? "ok" : "error", text: `${result.message} ${reach}`.trim() };
}

export function lastCheckLine(connection: BrokerConnection): string {
  if (connection.last_check_at === null) {
    return "Not tested yet.";
  }
  const result = connection.last_check_ok ? "OK" : "failed";
  const message = connection.last_check_message ? `: ${connection.last_check_message}` : "";
  return `Last test ${result} at ${formatAsOf(connection.last_check_at)}${message}`;
}

export function secretsLine(connection: BrokerConnection): string {
  if (!connection.secrets_readable) {
    return "Saved keys cannot be read; enter them again.";
  }
  return connection.secrets_set.length === 0
    ? "No keys saved."
    : `Saved keys: ${connection.secrets_set.join(", ")}.`;
}

/** Saved non-secret settings, labelled by the broker's own field labels. */
export function configRows(
  broker: BrokerInfo | undefined,
  connection: BrokerConnection,
): { label: string; value: string }[] {
  const labels = new Map((broker?.fields ?? []).map((f) => [f.name, f.label]));
  return Object.entries(connection.config)
    .filter(([, value]) => value !== "")
    .map(([name, value]) => ({ label: labels.get(name) ?? name, value }));
}

/** Connect (the broker login redirect) is offered only on the live connection that needs it. */
export function canConnect(connection: BrokerConnection, broker: BrokerInfo | undefined): boolean {
  return connection.is_live && broker?.auth === "redirect";
}

export function restartBanner(status: LiveStatus | null): string | null {
  return status?.restart_needed ? "Restart the backend to switch broker." : null;
}

/** Session and feed in one line each; nothing here is secret. */
export function sessionLine(status: LiveStatus): string {
  if (!status.session.connected) {
    return "not connected";
  }
  const until = status.session.expires_at ? formatAsOf(status.session.expires_at) : "unknown";
  return `connected until ${until}`;
}
