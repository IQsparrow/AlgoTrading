// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../api/connections";
import type { BrokerConnection, BrokerInfo, LiveStatus } from "../api/connections";
import { Connections } from "./Connections";

vi.mock("./ContractFilesCard", () => ({ ContractFilesCard: () => null }));
vi.mock("../api/connections", () => ({
  checkConnection: vi.fn(), createConnection: vi.fn(), deleteConnection: vi.fn(), getLiveDiagnostics: vi.fn(),
  getLiveLoginUrl: vi.fn(), getLiveStatus: vi.fn(), listBrokers: vi.fn(), listConnections: vi.fn(), logoutLive: vi.fn(),
  setConnectionLive: vi.fn(), updateConnection: vi.fn(),
}));

const broker: BrokerInfo = {
  id: "flattrade", name: "Flattrade", auth: "redirect", capabilities: ["quotes"], docs_url: null, notes: "", daily_login: true,
  data_cost: "free", orders: false,
  fields: [{ name: "api_key", label: "API key", secret: true, required: true, help: "", choices: null }],
};
const connection: BrokerConnection = {
  id: "c1", broker_id: "flattrade", broker_name: "Flattrade", label: "Main", config: {}, secrets_set: ["api_key"], secrets_readable: true,
  is_live: true, live_since: null, last_check_at: null, last_check_ok: null, last_check_message: null, created_at: "",
};
const status = { broker_id: "flattrade", restart_needed: false, session: { connected: true, expires_at: null }, feed: { state: "up", stale: false } } as unknown as LiveStatus;

function button(name: string): HTMLButtonElement {
  return screen.getByRole("button", { name }) as HTMLButtonElement;
}

beforeEach(() => {
  vi.mocked(api.listBrokers).mockResolvedValue({ items: [broker] });
  vi.mocked(api.listConnections).mockResolvedValue({ items: [connection] });
  vi.mocked(api.getLiveStatus).mockResolvedValue(status);
});
afterEach(() => { cleanup(); vi.resetAllMocks(); });

describe("Connections", () => {
  it("lets a member Test, Edit and Delete but disables Set live, Connect, Disconnect and Diagnostics with Owner only", async () => {
    render(<Connections role="member" />);
    await screen.findByText("Main");
    await screen.findByLabelText("Live session");
    for (const name of ["Stop live", "Connect", "Disconnect", "Diagnostics"]) {
      expect(button(name).disabled).toBe(true);
      expect(button(name).title).toBe("Owner only");
    }
    expect(screen.getAllByText("Owner only").length).toBeGreaterThan(0);
    for (const name of ["Test", "Edit", "Delete"]) expect(button(name).disabled).toBe(false);
  });

  it("enables the owner controls and calls the API only on click", async () => {
    vi.mocked(api.setConnectionLive).mockResolvedValue({ ...connection, is_live: false });
    render(<Connections role="owner" />);
    await screen.findByText("Main");
    expect(button("Stop live").disabled).toBe(false);
    expect(button("Diagnostics").disabled).toBe(false);
    expect(screen.queryByText("Owner only")).toBeNull();
    expect(api.setConnectionLive).not.toHaveBeenCalled();
    fireEvent.click(button("Stop live"));
    await waitFor(() => expect(api.setConnectionLive).toHaveBeenCalledWith("c1", false));
  });

  it("waits for the role before enabling owner controls", async () => {
    render(<Connections role={null} />);
    await screen.findByText("Main");
    expect(button("Stop live").title).toBe("Checking your role...");
    expect(button("Stop live").disabled).toBe(true);
  });

  it("asks in a dialog before deleting, and Cancel deletes nothing", async () => {
    vi.mocked(api.deleteConnection).mockResolvedValue(null);
    render(<Connections role="owner" />);
    await screen.findByText("Main");
    fireEvent.click(button("Delete"));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/Its saved keys are removed/)).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(api.deleteConnection).not.toHaveBeenCalled();
    fireEvent.click(button("Delete"));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(api.deleteConnection).toHaveBeenCalledWith("c1"));
  });

  it("opens the add form in a drawer and never prefills a saved secret", async () => {
    render(<Connections role="owner" />);
    await screen.findByText("Main");
    fireEvent.click(button("Edit"));
    const drawer = await screen.findByRole("dialog");
    expect(within(drawer).getByText("Edit Main")).toBeTruthy();
    expect(within(drawer).getByText(/saved/)).toBeTruthy();
    expect((within(drawer).getByLabelText(/API key/) as HTMLInputElement).value).toBe("");
    fireEvent.click(within(drawer).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("shows an empty state and a load error", async () => {
    vi.mocked(api.listConnections).mockResolvedValue({ items: [] });
    render(<Connections role="owner" />);
    expect(await screen.findByText(/No broker is connected yet/)).toBeTruthy();
    cleanup();
    vi.mocked(api.listBrokers).mockRejectedValue(new Error("backend down"));
    render(<Connections role="owner" />);
    expect(await screen.findByText(/backend down/)).toBeTruthy();
  });
});
