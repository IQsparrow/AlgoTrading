// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../api/connections";
import type { BrokerConnection, BrokerInfo, LiveStatus } from "../api/connections";
import { listInstruments } from "../api/market";
import type { Instrument } from "../api/types";
import { Connections } from "./Connections";

vi.mock("./ContractFilesCard", () => ({ ContractFilesCard: () => null }));
vi.mock("../api/market", () => ({ listInstruments: vi.fn() }));
// The real picker searches the server; this stand-in shows the selection and offers one other instrument.
vi.mock("./InstrumentPicker", () => ({
  InstrumentPicker: ({ label, selected, onSelect }: { label: string; selected: Instrument | null; onSelect: (i: Instrument) => void }) => (
    <div aria-label={label}>
      <span>Selected: {selected?.symbol ?? "none"}</span>
      <button type="button" onClick={() => onSelect({ id: "s1", symbol: "SENSEX26DECFUT", exchange: "BSE", segment: "FUT", name: "", lot_size: 20,
        tick_size: "0.05", active: true, expiry_date: "2026-12-24", instrument_token: "1122" })}>Pick SENSEX future</button>
    </div>
  ),
}));
vi.mock("../api/connections", () => ({
  checkConnection: vi.fn(), createConnection: vi.fn(), deleteConnection: vi.fn(), getLiveDiagnostics: vi.fn(),
  getLiveLoginUrl: vi.fn(), getLiveStatus: vi.fn(), listBrokers: vi.fn(), listConnections: vi.fn(), logoutLive: vi.fn(),
  setConnectionLive: vi.fn(), updateConnection: vi.fn(),
}));

const broker: BrokerInfo = {
  id: "flattrade", name: "Flattrade", auth: "redirect", capabilities: ["live_quotes"], docs_url: null, notes: "", daily_login: true,
  data_cost: "free", orders: false,
  fields: [{ name: "api_key", label: "API key", secret: true, required: true, help: "", choices: null }],
};
const connection: BrokerConnection = {
  id: "c1", broker_id: "flattrade", broker_name: "Flattrade", label: "Main", config: {}, secrets_set: ["api_key"], secrets_readable: true,
  is_live: true, live_since: null, last_check_at: null, last_check_ok: null, last_check_message: null, created_at: "",
};
/** Today is 12 Dec 2026 in these tests' data: the December future is the current month, November has expired. */
const future = (id: string, expiry: string, token: string | null): Instrument => ({
  id, symbol: `NIFTY${expiry}FUT`, exchange: "NSE", segment: "FUT", name: "NIFTY", lot_size: 65, tick_size: "0.1", active: true,
  underlying_symbol: "NIFTY", expiry_date: expiry, data_source: token === null ? "synthetic" : "scrip_master", instrument_token: token,
});
const status = { broker_id: "flattrade", restart_needed: false, session: { connected: true, expires_at: null }, feed: { state: "up", stale: false } } as unknown as LiveStatus;

function button(name: string): HTMLButtonElement {
  return screen.getByRole("button", { name }) as HTMLButtonElement;
}

beforeEach(() => {
  vi.mocked(api.listBrokers).mockResolvedValue({ items: [broker] });
  vi.mocked(api.listConnections).mockResolvedValue({ items: [connection] });
  vi.mocked(api.getLiveStatus).mockResolvedValue(status);
  vi.mocked(listInstruments).mockResolvedValue([future("f0", "2026-11-25", "111"), future("f2", "2027-01-26", "333"), future("f1", "2099-12-30", null), future("fc", "2026-12-29", "222")]);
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

  it("offers no Set live for a broker without live quotes, so it can never replace the live one", async () => {
    const upstox: BrokerInfo = { ...broker, id: "upstox", name: "Upstox", auth: "token", capabilities: ["live_depth"] };
    vi.mocked(api.listBrokers).mockResolvedValue({ items: [broker, upstox] });
    vi.mocked(api.listConnections).mockResolvedValue({ items: [{ ...connection, is_live: false }, { ...connection, id: "c2", broker_id: "upstox", label: "Order flow", is_live: false }] });
    render(<Connections role="owner" />);
    const card = (await screen.findByText("Order flow")).closest("li") as HTMLElement;
    expect(within(card).queryByRole("button", { name: "Set live" })).toBeNull();
    expect(within(card).getByRole("button", { name: "Test" })).toBeTruthy();
    expect(within(screen.getByText("Main").closest("li") as HTMLElement).getByRole("button", { name: "Set live" })).toBeTruthy();
  });

  it("enables the owner controls and calls the API only on click", async () => {
    vi.mocked(api.setConnectionLive).mockResolvedValue({ ...connection, is_live: false });
    render(<Connections role="owner" />);
    await screen.findByText("Main");
    expect(button("Stop live").disabled).toBe(false);
    await waitFor(() => expect(button("Diagnostics").disabled).toBe(false));
    expect(screen.queryByText("Owner only")).toBeNull();
    expect(api.setConnectionLive).not.toHaveBeenCalled();
    fireEvent.click(button("Stop live"));
    await waitFor(() => expect(api.setConnectionLive).toHaveBeenCalledWith("c1", false));
  });

  it("Diagnostics sends the NIFTY current-month future's token and exchange, and a picked instrument's (fault 3)", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-12T05:00:00Z"));
    vi.mocked(api.getLiveDiagnostics).mockResolvedValue({ quotes: { stat: "Ok" }, series_rows: 0 });
    render(<Connections role="owner" />);
    expect(await screen.findByText("Selected: NIFTY2026-12-29FUT")).toBeTruthy();
    expect(listInstruments).toHaveBeenCalledWith({ segment: "FUT", underlying: "NIFTY", limit: 50 });
    expect(screen.getByText("Checks NIFTY2026-12-29FUT on NFO.")).toBeTruthy();
    fireEvent.click(button("Diagnostics"));
    await waitFor(() => expect(api.getLiveDiagnostics).toHaveBeenCalledWith("222", "NFO"));
    expect(await screen.findByText(/series_rows/)).toBeTruthy();
    fireEvent.click(button("Pick SENSEX future"));
    fireEvent.click(button("Diagnostics"));
    await waitFor(() => expect(api.getLiveDiagnostics).toHaveBeenLastCalledWith("1122", "BFO"));
    vi.useRealTimers();
  });

  it("keeps Diagnostics off with a reason when no NIFTY future with a broker token is listed", async () => {
    vi.mocked(listInstruments).mockResolvedValue([future("f1", "2099-12-30", null)]);
    render(<Connections role="owner" />);
    expect(await screen.findByText(/No NIFTY future with a broker token is listed/)).toBeTruthy();
    expect(button("Diagnostics").disabled).toBe(true);
    expect(api.getLiveDiagnostics).not.toHaveBeenCalled();
  });

  it("shows the session until an IST time and why the feed is in its state", async () => {
    vi.mocked(api.getLiveStatus).mockResolvedValue({
      ...status, session: { connected: true, issued_at: "2026-12-12T03:00:00Z", expires_at: "2026-12-12T18:00:00Z" },
      feed: { state: "IDLE", stale: true, last_message_age_seconds: null, last_message_at: null, subscriptions: 0, last_error: "" },
    } as unknown as LiveStatus);
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-12T05:00:00Z"));
    render(<Connections role="owner" />);
    expect(await screen.findByText("connected until 23:30 IST")).toBeTruthy();
    expect(screen.getByText(/Live feed not started on the server \(LIVE_FEED_ENABLED is off or the server needs a restart\)/)).toBeTruthy();
    vi.useRealTimers();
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
