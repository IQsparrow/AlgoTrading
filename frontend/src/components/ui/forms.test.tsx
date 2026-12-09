// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { defaultHidden } from "../../lib/tableColumns";
import { DataTable, type TableColumn } from "./DataTable";
import { StepForm, StepSummary } from "./StepForm";
import { showColumn } from "./tableTestUtils";

beforeEach(() => window.localStorage.clear());
afterEach(cleanup);

type Row = { id: string };
const col = (key: string, extra: Partial<TableColumn<Row>> = {}): TableColumn<Row> => ({ key, label: key.toUpperCase(), render: () => `${key}-cell`, ...extra });
const headers = () => screen.getAllByRole("columnheader").map((h) => h.textContent);

describe("DataTable column chooser", () => {
  it("shows every column and no chooser up to six", () => {
    render(<DataTable label="Small" rows={[{ id: "1" }]} rowKey={(r) => r.id} columns={["a", "b", "c", "d", "e", "f"].map((k) => col(k))} />);
    expect(headers()).toEqual(["A", "B", "C", "D", "E", "F"]);
    expect(screen.queryByText(/Columns/)).toBeNull();
  });

  it("shows six by default, hides optional columns first, keeps the first and pinned columns, and remembers the choice", () => {
    const columns = [col("a"), col("b", { optional: true }), col("c"), col("d"), col("e"), col("f"), col("g"), col("h"), col("act", { pinned: true })];
    expect(defaultHidden(columns)).toEqual(["b", "h"]);
    const { unmount } = render(<DataTable label="Wide" rows={[{ id: "1" }]} rowKey={(r) => r.id} columns={columns} />);
    expect(headers()).toEqual(["A", "C", "D", "E", "F", "G", "ACT"]);
    expect(screen.getByText("Columns (2 hidden)")).toBeTruthy();
    showColumn("Wide", "B");
    expect(headers()).toEqual(["A", "B", "C", "D", "E", "F", "G", "ACT"]);
    const menuBoxes = () => { const d = document.querySelector("details.ui-columns") as HTMLDetailsElement; d.open = true; fireEvent(d, new Event("toggle")); return within(screen.getByRole("group", { name: "Columns shown in Wide" })).getAllByRole("checkbox"); };
    const boxes = menuBoxes();
    expect(boxes).toHaveLength(8); // the pinned column is not offered
    expect((boxes[0] as HTMLInputElement).disabled).toBe(true); // nor can the first be hidden
    unmount();
    render(<DataTable label="Wide" rows={[{ id: "1" }]} rowKey={(r) => r.id} columns={columns} />);
    expect(headers()).toContain("B"); // kept in this browser
  });
});

describe("StepForm", () => {
  it("moves between steps, keeps hidden steps in the page, and ends on the review", async () => {
    const cancel = vi.fn();
    render(<StepForm label="New thing" onCancel={cancel} steps={[
      { id: "one", label: "First", content: <label>Name<input /></label>, complete: true },
      { id: "two", label: "Second", content: <p>second step</p> },
    ]} review={{ content: <StepSummary items={[{ label: "Name", value: "x" }, { label: "Size", value: "", missing: true }]} /> }} />);
    expect(screen.getByRole("button", { name: "First, done" }).getAttribute("aria-current")).toBe("step");
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "kept" } });
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    const firstPanel = document.getElementById(screen.getByRole("button", { name: "First, done" }).getAttribute("aria-controls") ?? "");
    expect(firstPanel?.hidden).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Next: Review" }));
    expect(screen.getByRole("region", { name: "Review" }).textContent).toContain("Not chosen yet");
    expect(screen.queryByRole("button", { name: /^Next/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "First, done" }));
    expect((screen.getByLabelText("Name") as HTMLInputElement).value).toBe("kept");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(cancel).toHaveBeenCalled();
  });
});
