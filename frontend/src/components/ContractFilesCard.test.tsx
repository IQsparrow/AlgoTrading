// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as fno from "../api/fno";
import type { MasterImportRow, MasterRefresh, MasterStatus } from "../api/fno";
import { ContractFilesCard } from "./ContractFilesCard";

vi.mock("../api/fno", () => ({ getMasterStatus: vi.fn(), refreshMaster: vi.fn() }));

const SHA = "abcdef0123456789".repeat(4);
const row = (over: Partial<MasterImportRow> = {}): MasterImportRow => ({
  kind: "nfo", label: "NFO contracts", status: "ok", reason: "", trigger: "daily", started_at: "2026-12-04T01:00:00Z", finished_at: "2026-12-04T01:00:30Z",
  snapshot_date: "2026-12-04", sha256: SHA, size_bytes: 7_340_032, counts: { rows: 91234 }, ...over,
});
const status: MasterStatus = {
  files: [
    { kind: "nfo", label: "NFO contracts", enabled: true, latest: row(), last_good: row() },
    { kind: "bfo", label: "BFO contracts", enabled: true, latest: row({ kind: "bfo", label: "BFO contracts", status: "failed", reason: "<b>bad</b> download: HTTP 503", counts: {} }), last_good: null },
  ],
  underlyings: { "index:NFO": { active: 4, inactive: 1 }, "stock:NFO": { active: 190, inactive: 7 }, "index:BFO": { active: 2, inactive: 0 } },
  indices: { NSE: 120, BSE: 26 },
  indices_not_tradable: 3,
  contracts_active: 123456,
  refresh_enabled: true,
  refresh_at_ist: "07:45",
};

beforeEach(() => {
  vi.mocked(fno.getMasterStatus).mockResolvedValue(status);
});
afterEach(() => { cleanup(); vi.resetAllMocks(); });

describe("ContractFilesCard", () => {
  it("shows each file's status, size, rows and short hash, and the failure reason as plain text", async () => {
    render(<ContractFilesCard role="member" />);
    const table = await screen.findByRole("region", { name: "Contract file imports" });
    const [, ok, failed] = within(table).getAllByRole("row");
    expect(ok.textContent).toContain("Imported");
    expect(ok.textContent).toContain("7.0 MB");
    expect(ok.textContent).toContain("91,234");
    expect(ok.textContent).toContain("04 Dec");
    const code = within(ok).getByText(SHA.slice(0, 12));
    expect(code.getAttribute("title")).toBe(SHA);
    expect(failed.textContent).toContain("Failed");
    expect(within(failed).getByText(/<b>bad<\/b> download: HTTP 503/)).toBeTruthy();
    expect(failed.querySelector("b")).toBeNull();
  });

  it("summarises underlyings, indices, contracts and the daily refresh time", async () => {
    render(<ContractFilesCard role="member" />);
    await screen.findByRole("region", { name: "Contract file imports" });
    const summary = screen.getByText("Indices on NFO (underlyings)").closest("dl") as HTMLElement;
    expect(summary.textContent).toContain("4 active, 1 inactive");
    expect(summary.textContent).toContain("190 active, 7 inactive");
    expect(summary.textContent).toContain("BSE 26, NSE 120");
    expect(summary.textContent).toContain("1,23,456");
    expect(summary.textContent).toContain("every day at 07:45 IST");
  });

  it("offers Refresh now to the owner only", async () => {
    const { rerender } = render(<ContractFilesCard role="member" />);
    await screen.findByRole("region", { name: "Contract file imports" });
    expect(screen.queryByRole("button", { name: "Refresh now" })).toBeNull();
    rerender(<ContractFilesCard role="owner" />);
    expect(screen.getByRole("button", { name: "Refresh now" })).toBeTruthy();
  });

  it("disables the button while the import runs, then reloads the status and lists every file's result", async () => {
    let finish: (value: MasterRefresh) => void = () => undefined;
    vi.mocked(fno.refreshMaster).mockReturnValue(new Promise((resolve) => { finish = resolve; }));
    render(<ContractFilesCard role="owner" />);
    await screen.findByRole("region", { name: "Contract file imports" });
    fireEvent.click(screen.getByRole("button", { name: "Refresh now" }));
    const busy = await screen.findByRole("button", { name: "Refreshing..." });
    expect((busy as HTMLButtonElement).disabled).toBe(true);
    expect(fno.refreshMaster).toHaveBeenCalledTimes(1);
    finish({ results: [
      { kind: "nfo", label: "NFO contracts", status: "unchanged", reason: "same file as before" },
      { kind: "bfo", label: "BFO contracts", status: "failed", reason: "download timed out" },
    ] });
    const list = await screen.findByRole("list", { name: "Refresh results" });
    expect(list.textContent).toContain("NFO contracts: Unchanged - same file as before");
    expect(list.textContent).toContain("BFO contracts: Failed - download timed out");
    await waitFor(() => expect((screen.getByRole("button", { name: "Refresh now" }) as HTMLButtonElement).disabled).toBe(false));
    expect(fno.getMasterStatus).toHaveBeenCalledTimes(2);
  });

  it("shows a refused refresh as an error", async () => {
    vi.mocked(fno.refreshMaster).mockRejectedValue(new Error("Only the owner can refresh."));
    render(<ContractFilesCard role="owner" />);
    await screen.findByRole("region", { name: "Contract file imports" });
    fireEvent.click(screen.getByRole("button", { name: "Refresh now" }));
    expect(await screen.findByText("Only the owner can refresh.")).toBeTruthy();
  });
});
