import { describe, expect, it } from "vitest";
import { ApiError } from "../api/client";
import type { BrokerConnection, BrokerInfo, LiveStatus } from "../api/connections";
import {
  buildCreateBody,
  buildPatchBody,
  canConnect,
  checkOutcome,
  choiceOptions,
  configRows,
  errorText,
  initialInputs,
  initialViewFor,
  lastCheckLine,
  problemLines,
  restartBanner,
  secretsLine,
  sessionLine,
  validateForm,
} from "./connections";

const broker: BrokerInfo = {
  id: "flattrade",
  name: "Flattrade",
  auth: "redirect",
  capabilities: ["quotes"],
  fields: [
    { name: "user_id", label: "User id", secret: false, required: true, help: "", choices: null },
    { name: "api_key", label: "API key", secret: true, required: true, help: "", choices: null },
    { name: "region", label: "Region", secret: false, required: false, help: "", choices: ["in", "sg"] },
  ],
  docs_url: null,
  notes: "",
  daily_login: true,
  data_cost: "free",
  orders: false,
};

const saved: BrokerConnection = {
  id: "c1",
  broker_id: "flattrade",
  broker_name: "Flattrade",
  label: "Main",
  config: { user_id: "FZ1", region: "in" },
  secrets_set: ["api_key"],
  secrets_readable: true,
  is_live: true,
  live_since: "2026-11-27T03:45:00+00:00",
  last_check_at: null,
  last_check_ok: null,
  last_check_message: null,
  created_at: "2026-11-27T03:00:00+00:00",
};

describe("initialInputs", () => {
  it("prefills non-secret settings and never a secret", () => {
    expect(initialInputs(broker, saved)).toEqual({ user_id: "FZ1", api_key: "", region: "in" });
    expect(initialInputs(broker, null)).toEqual({ user_id: "", api_key: "", region: "" });
  });
});

describe("validateForm", () => {
  it("needs a label and every required field on create", () => {
    expect(validateForm(broker, " ", { user_id: "", api_key: "", region: "" }, null)).toEqual([
      "Label is required.",
      "User id is required.",
      "API key is required.",
    ]);
  });

  it("accepts a blank secret on edit when one is already saved", () => {
    const inputs = { user_id: "FZ1", api_key: "", region: "in" };
    expect(validateForm(broker, "Main", inputs, saved)).toEqual([]);
    expect(validateForm(broker, "Main", inputs, { ...saved, secrets_set: [] })).toEqual([
      "API key is required.",
    ]);
  });
});

describe("request bodies", () => {
  it("sends only filled-in values on create", () => {
    const body = buildCreateBody(broker, " Main ", { user_id: " FZ1 ", api_key: "k", region: "" });
    expect(body).toEqual({
      broker_id: "flattrade",
      label: "Main",
      values: { user_id: "FZ1", api_key: "k" },
    });
  });

  it("keeps a secret left blank and sends only changed settings", () => {
    const unchanged = buildPatchBody(broker, "Main", { user_id: "FZ1", api_key: "", region: "in" }, saved);
    expect(unchanged).toEqual({});
    const changed = buildPatchBody(
      broker,
      "Main 2",
      { user_id: "FZ2", api_key: "new", region: "" },
      saved,
    );
    expect(changed).toEqual({ label: "Main 2", values: { user_id: "FZ2", api_key: "new", region: "" } });
  });
});

describe("choiceOptions", () => {
  it("accepts plain values and labelled values, and no choices", () => {
    expect(choiceOptions(broker.fields[2])).toEqual([
      { value: "in", label: "in" },
      { value: "sg", label: "sg" },
    ]);
    const labelled = { ...broker.fields[2], choices: [{ value: "in", label: "India" }, { value: "x" }] };
    expect(choiceOptions(labelled)).toEqual([
      { value: "in", label: "India" },
      { value: "x", label: "x" },
    ]);
    expect(choiceOptions(broker.fields[0])).toEqual([]);
  });
});

describe("errors", () => {
  it("reads 422 problems as lines in each supported shape", () => {
    expect(problemLines({ problems: ["a", "b"] })).toEqual(["a", "b"]);
    expect(problemLines({ problems: [{ field: "api_key", message: "too short" }] })).toEqual([
      "api_key: too short",
    ]);
    expect(problemLines({ problems: { api_key: "missing" } })).toEqual(["api_key: missing"]);
    expect(problemLines(undefined)).toEqual([]);
    expect(problemLines({})).toEqual([]);
  });

  it("says owner only on FORBIDDEN and appends problems otherwise", () => {
    expect(errorText(new ApiError(403, "FORBIDDEN", "no"))).toBe("Only the owner can do this.");
    const invalid = new ApiError(422, "VALIDATION_ERROR", "Invalid values.", { problems: ["User id is required."] });
    expect(errorText(invalid)).toBe("Invalid values. User id is required.");
    expect(errorText(new Error("boom"))).toBe("boom");
  });
});

describe("check and status text", () => {
  it("says whether the broker itself answered", () => {
    expect(checkOutcome({ ok: true, message: "Session valid.", live: true })).toEqual({
      tone: "ok",
      text: "Session valid. The broker answered.",
    });
    const local = checkOutcome({ ok: false, message: "Missing key.", live: false });
    expect(local.tone).toBe("error");
    expect(local.text).toContain("the broker was not contacted");
  });

  it("describes the last test in IST", () => {
    expect(lastCheckLine(saved)).toBe("Not tested yet.");
    const line = lastCheckLine({
      ...saved,
      last_check_at: "2026-11-27T04:00:00+00:00",
      last_check_ok: false,
      last_check_message: "token expired",
    });
    expect(line).toContain("Last test failed at");
    expect(line).toContain("09:30");
    expect(line).toContain(": token expired");
  });

  it("flags unreadable keys and lists saved key names only", () => {
    expect(secretsLine(saved)).toBe("Saved keys: api_key.");
    expect(secretsLine({ ...saved, secrets_set: [] })).toBe("No keys saved.");
    expect(secretsLine({ ...saved, secrets_readable: false })).toBe(
      "Saved keys cannot be read; enter them again.",
    );
  });

  it("labels saved settings with the broker's field labels and hides empty ones", () => {
    expect(configRows(broker, { ...saved, config: { user_id: "FZ1", region: "" } })).toEqual([
      { label: "User id", value: "FZ1" },
    ]);
    expect(configRows(undefined, saved)[0].label).toBe("user_id");
  });
});

describe("live actions", () => {
  it("offers Connect only on the live connection of a redirect broker", () => {
    expect(canConnect(saved, broker)).toBe(true);
    expect(canConnect({ ...saved, is_live: false }, broker)).toBe(false);
    expect(canConnect(saved, { ...broker, auth: "token" })).toBe(false);
    expect(canConnect(saved, undefined)).toBe(false);
  });

  const status = {
    session: { connected: true, issued_at: null, expires_at: "2026-11-27T10:00:00+00:00" },
    feed: { state: "CONNECTED", stale: false },
    broker_id: "flattrade",
    restart_needed: true,
  } as unknown as LiveStatus;

  it("asks for a restart only when the backend says so", () => {
    expect(restartBanner(status)).toBe("Restart the backend to switch broker.");
    expect(restartBanner({ ...status, restart_needed: false })).toBeNull();
    expect(restartBanner(null)).toBeNull();
  });

  it("summarises the session", () => {
    expect(sessionLine(status)).toContain("connected until");
    expect(sessionLine({ ...status, session: { ...status.session, connected: false } })).toBe(
      "not connected",
    );
  });
});

describe("initialViewFor", () => {
  it("opens Connections after the broker login redirect", () => {
    expect(initialViewFor("?flattrade=connected")).toBe("connections");
    expect(initialViewFor("?flattrade=error&message=x")).toBe("connections");
    expect(initialViewFor("")).toBeNull();
  });
});
