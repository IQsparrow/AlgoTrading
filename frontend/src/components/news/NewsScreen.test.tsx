/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import * as api from "../../api/news";
import type { NewsEvent } from "../../api/news";
import { fromIstParts, toIstParts } from "../../lib/news";
import { NewsScreen } from "./NewsScreen";

vi.mock("../../api/news", () => ({ listNews: vi.fn(), getNewsEvent: vi.fn(), createNewsEvent: vi.fn(), correctNewsEvent: vi.fn(), importNews: vi.fn() }));

const cpi: NewsEvent = {
  id: "e1", version: 1, known_at: "2026-12-01T06:00:00Z", origin: "manual", backfilled: false, title: "US CPI (YoY)", summary: "", category: "economic_release",
  status: "scheduled", importance: "high", country: "US", currency: "USD", scheduled_at: "2026-12-15T13:30:45Z", occurred_at: null, actual: null,
  consensus: "3.1", previous: "3.2", unit: "%", source_name: "", source_url: "",
};

beforeEach(() => {
  window.localStorage.clear();
  vi.mocked(api.listNews).mockResolvedValue({ items: [cpi], total: 1 });
  vi.mocked(api.getNewsEvent).mockResolvedValue({ ...cpi, history: [cpi] });
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("News events", () => {
  it("lists events with the time in IST and the values with their unit", async () => {
    render(<NewsScreen role="owner" />);
    expect(await screen.findByText("15 Dec 2026, 19:00 IST")).toBeTruthy();
    expect(screen.getByText("3.1%")).toBeTruthy();
  });

  it("gives a member the list and no way to write", async () => {
    render(<NewsScreen role="member" />);
    fireEvent.click(await screen.findByRole("button", { name: cpi.title }));
    await screen.findByText("History");
    for (const name of ["Add event", "Import file", "Correct"]) expect(screen.queryByRole("button", { name })).toBeNull();
  });

  it("adds an event typed in IST", async () => {
    vi.mocked(api.createNewsEvent).mockResolvedValue({ ...cpi, history: [cpi] });
    render(<NewsScreen role="owner" />);
    fireEvent.click(await screen.findByRole("button", { name: "Add event" }));
    const form = within(screen.getByRole("form", { name: "New event" }));
    fireEvent.change(form.getByLabelText("Title"), { target: { value: "RBI policy" } });
    fireEvent.change(form.getByLabelText("Scheduled date"), { target: { value: "2026-12-08" } });
    fireEvent.change(form.getByLabelText("Scheduled time"), { target: { value: "10:00" } });
    fireEvent.click(form.getByRole("button", { name: "Add event" }));
    await waitFor(() => expect(api.createNewsEvent).toHaveBeenCalled());
    expect(vi.mocked(api.createNewsEvent).mock.calls[0][1]).toMatchObject({ title: "RBI policy", scheduled_at: "2026-12-08T10:00:00+05:30", occurred_at: null, actual: null });
    expect(await screen.findByText("Event added.")).toBeTruthy();
  });

  it("corrects one value and leaves the rest, seconds included", async () => {
    vi.mocked(api.correctNewsEvent).mockResolvedValue({ ...cpi, version: 2, actual: "3.4", history: [cpi] });
    render(<NewsScreen role="owner" />);
    fireEvent.click(await screen.findByRole("button", { name: cpi.title }));
    fireEvent.click(await screen.findByRole("button", { name: "Correct" }));
    fireEvent.change(screen.getByLabelText("Actual"), { target: { value: "3.4" } });
    fireEvent.click(screen.getByRole("button", { name: "Save correction" }));
    await waitFor(() => expect(api.correctNewsEvent).toHaveBeenCalled());
    expect(vi.mocked(api.correctNewsEvent).mock.calls[0][1]).toMatchObject({ actual: "3.4", consensus: "3.1", scheduled_at: cpi.scheduled_at });
  });

  it("checks a file before importing it, and shows the lines it cannot read", async () => {
    vi.mocked(api.importNews)
      .mockRejectedValueOnce(new ApiError(422, "VALIDATION_ERROR", "1 of 2 rows cannot be read; nothing was imported", { rows: [{ line: 3, message: "title is required" }] }))
      .mockResolvedValue({ dry_run: true, already_imported: false, rows: 2, created: 2, changed: 0, unchanged: 0, preview: [] });
    render(<NewsScreen role="owner" />);
    fireEvent.click(await screen.findByRole("button", { name: "Import file" }));
    const file = new File(["title"], "events.csv", { type: "text/csv" });
    const input = screen.getByLabelText("CSV or JSON file");
    fireEvent.input(input, { target: { files: [file] } });
    fireEvent.click(screen.getByRole("button", { name: "Check file" }));
    expect(await screen.findByText("Line 3: title is required")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Import \d/ })).toBeNull();

    fireEvent.input(input, { target: { files: [file] } });
    fireEvent.click(screen.getByRole("button", { name: "Check file" }));
    fireEvent.click(await screen.findByRole("button", { name: "Import 2 events" }));
    await waitFor(() => expect(vi.mocked(api.importNews).mock.calls.slice(-1)[0]).toEqual([file, false]));
    expect(vi.mocked(api.importNews).mock.calls.slice(0, 2).map((c) => c[1])).toEqual([true, true]);
  });
});

describe("IST form values", () => {
  it("keeps a date as a date and moves a time across midnight correctly", () => {
    expect(toIstParts("2026-12-08")).toEqual({ date: "2026-12-08", time: "" });
    expect(toIstParts("2026-12-07T20:00:00Z")).toEqual({ date: "2026-12-08", time: "01:30" });
    expect(fromIstParts("2026-12-08", "", null)).toBe("2026-12-08");
    expect(fromIstParts("", "10:00", null)).toBeNull();
  });
});
